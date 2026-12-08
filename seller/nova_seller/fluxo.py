"""O ciclo que roda no servidor: busca pedidos, organiza o envio e baixa as etiquetas."""

import io
import logging
import time
import zipfile

from . import config, db
from .shopee import ErroShopee

log = logging.getLogger("fluxo")

STATUS_ENVIADO = {"SHIPPED", "TO_CONFIRM_RECEIVE", "COMPLETED"}
STATUS_CANCELADO = {"CANCELLED", "IN_CANCEL"}
MAX_TENTATIVAS = 5
DIA = 86400


class Fluxo:
    def __init__(self, shopee, banco):
        self.shopee = shopee
        self.banco = banco
        self.ultima_busca = None

    # ---------- 1. sincronizar ----------
    def sincronizar(self):
        """Traz tudo que mudou na Shopee. Na primeira vez olha 15 dias (o máximo por chamada)."""
        agora = int(time.time())
        desde = self.ultima_busca - 600 if self.ultima_busca else agora - 15 * DIA + 60
        lista = self.shopee.listar_pedidos(desde, agora)
        # Rede de segurança: reconsulta os que estão em aberto aqui, sem olhar data.
        abertos = [p["order_sn"] for p in self.banco.todos(
            "SELECT order_sn FROM pedidos WHERE situacao NOT IN (?, ?)", (db.ENVIADO, db.CANCELADO))]
        sns = sorted({p["order_sn"] for p in lista} | set(abertos))
        for d in self.shopee.detalhes(sns) if sns else []:
            p = self.banco.salvar_da_shopee(d)
            self._seguir_status(p)
        self.ultima_busca = agora
        return len(sns)

    def _seguir_status(self, p):
        s = p["status_shopee"]
        if s in STATUS_CANCELADO and p["situacao"] != db.CANCELADO:
            self.banco.atualizar(p["order_sn"], situacao=db.CANCELADO)
            self.banco.evento(p["order_sn"], "cancelado", f"estava em {p['situacao']}")
        elif s in STATUS_ENVIADO and p["situacao"] != db.ENVIADO:
            self.banco.atualizar(p["order_sn"], situacao=db.ENVIADO, enviado_em=int(time.time()))
            self.banco.evento(p["order_sn"], "enviado", s)

    # ---------- 2. etiquetas ----------
    def processar_novos(self):
        pendentes = self.banco.todos(
            "SELECT * FROM pedidos WHERE situacao IN (?, ?) AND status_shopee IN ('READY_TO_SHIP','PROCESSED')"
            " AND tentativas < ? ORDER BY enviar_ate", (db.NOVO, db.ERRO, MAX_TENTATIVAS))
        for p in pendentes:
            try:
                self._gerar_etiqueta(p)
            except (ErroShopee, RuntimeError, KeyError, IndexError) as e:
                self.banco.atualizar(p["order_sn"], situacao=db.ERRO, erro=str(e)[:300],
                                     tentativas=(p["tentativas"] or 0) + 1)
                self.banco.evento(p["order_sn"], "erro", e)
                log.warning("pedido %s: %s", p["order_sn"], e)

    def _gerar_etiqueta(self, p):
        sn, pacote = p["order_sn"], p["package_number"]
        if p["status_shopee"] == "READY_TO_SHIP":
            if not config.ORGANIZAR_ENVIO:
                return  # Organizar envio está desligado: espera fazer pela Central do Vendedor.
            self.shopee.organizar_envio(sn, pacote, self._escolher_envio(sn, pacote))
            self.banco.evento(sn, "envio_organizado")

        rastreio = self.shopee.rastreio(sn, pacote)
        if not rastreio:
            # Logo depois do ship_order a Shopee pode demorar a gerar o rastreio: tenta no próximo ciclo.
            raise RuntimeError("rastreio ainda não disponível")

        tipo = self.shopee.tipo_documento(sn, pacote)
        self.shopee.criar_documento(sn, pacote, rastreio, tipo)
        for _ in range(10):
            status = self.shopee.status_documento(sn, pacote, tipo)
            if status == "READY":
                break
            if status == "FAILED":
                raise RuntimeError("a Shopee não conseguiu gerar a etiqueta")
            time.sleep(2)
        else:
            raise RuntimeError("etiqueta ainda processando")

        arquivo = self._salvar_etiqueta(sn, self.shopee.baixar_documento(sn, pacote, tipo))
        self.banco.atualizar(sn, situacao=db.ETIQUETA_PRONTA, rastreio=rastreio, tipo_documento=tipo,
                             etiqueta=arquivo, erro=None)
        self.banco.evento(sn, "etiqueta_pronta", arquivo)

    def _escolher_envio(self, sn, pacote):
        """Monta o pickup/dropoff que o get_shipping_parameter pedir."""
        par = self.shopee.parametros_envio(sn, pacote)
        precisa = par.get("info_needed") or {}
        modo = config.MODO_ENVIO
        if modo == "auto":
            modo = "dropoff" if "dropoff" in precisa else "pickup" if "pickup" in precisa else "non_integrated"

        if modo == "pickup":
            enderecos = (par.get("pickup") or {}).get("address_list") or []
            if not enderecos:
                raise RuntimeError("a Shopee pediu coleta, mas não mandou endereço")
            end = next((e for e in enderecos if "pickup_address" in (e.get("address_flag") or [])), enderecos[0])
            dados = {"address_id": end["address_id"]}
            horarios = end.get("time_slot_list") or []
            if "pickup_time_id" in precisa.get("pickup", []):
                if not horarios:
                    raise RuntimeError("sem horário de coleta disponível")
                dados["pickup_time_id"] = horarios[0]["pickup_time_id"]
            return {"pickup": dados}

        if modo == "dropoff":
            dados = {}
            campos = precisa.get("dropoff", [])
            if "branch_id" in campos:
                agencias = (par.get("dropoff") or {}).get("branch_list") or []
                if not agencias:
                    raise RuntimeError("a Shopee pediu agência de postagem, mas não mandou nenhuma")
                dados["branch_id"] = agencias[0]["branch_id"]
            if "sender_real_name" in campos:
                if not config.NOME_REMETENTE:
                    raise RuntimeError("defina SELLER_NOME_REMETENTE para postagem")
                dados["sender_real_name"] = config.NOME_REMETENTE
            return {"dropoff": dados}

        return {"non_integrated": {}}

    def _salvar_etiqueta(self, sn, conteudo):
        """A Shopee devolve PDF, ou ZIP com ZPL/PDF dentro (etiqueta térmica)."""
        config.preparar_pastas()
        if conteudo[:4] == b"%PDF":
            destino = config.PASTA_ETIQUETAS / f"{sn}.pdf"
            destino.write_bytes(conteudo)
            return str(destino)
        if conteudo[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(conteudo)) as z:
                nome = next(n for n in z.namelist() if not n.endswith("/"))
                ext = ".pdf" if z.read(nome)[:4] == b"%PDF" else ".zpl"
                destino = config.PASTA_ETIQUETAS / f"{sn}{ext}"
                destino.write_bytes(z.read(nome))
                return str(destino)
        raise RuntimeError(f"formato de etiqueta desconhecido: {conteudo[:20]!r}")

    # ---------- ciclo ----------
    def ciclo(self):
        n = self.sincronizar()
        self.processar_novos()
        return n


def bipar(banco, codigo):
    """Leitor de código de barras: aceita rastreio, número do pedido ou do pacote."""
    codigo = (codigo or "").strip()
    if codigo.upper() == "NP-COLETA":
        from .manual import coleta
        n = coleta(banco)
        return {"ok": True, "tipo": "coleta", "mensagem": f"Coleta registrada: {n} pedido(s) enviados"}
    p = banco.um("SELECT * FROM pedidos WHERE rastreio = ? OR order_sn = ? OR package_number = ?",
                 (codigo, codigo, codigo))
    if not p:
        return {"ok": False, "tipo": "nao_encontrado", "mensagem": f"Código {codigo} não encontrado"}
    sn = p["order_sn"]
    if p["situacao"] == db.CANCELADO:
        return {"ok": False, "tipo": "cancelado", "order_sn": sn,
                "mensagem": f"PEDIDO {sn} CANCELADO: NÃO ENVIAR"}
    if p["situacao"] in (db.EMBALADO, db.ENVIADO):
        quando = time.strftime("%H:%M", time.localtime(p["embalado_em"] or p["enviado_em"] or 0))
        return {"ok": False, "tipo": "repetido", "order_sn": sn,
                "mensagem": f"JÁ EMBALADO às {quando}: pedido {sn}"}
    banco.atualizar(sn, situacao=db.EMBALADO, embalado_em=int(time.time()))
    banco.evento(sn, "embalado", codigo)
    return {"ok": True, "tipo": "embalado", "order_sn": sn, "mensagem": f"Pedido {sn} embalado"}
