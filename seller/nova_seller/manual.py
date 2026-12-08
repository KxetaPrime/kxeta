"""Modo manual (enquanto a API da Shopee não libera): os pedidos chegam pela extensão Etiqueta Bonita."""

import base64
import json
import re
import time

from . import config, db

SN_VALIDO = re.compile(r"^[0-9A-Z]{10,20}$")
CODIGO_COLETA = "NP-COLETA"


def _prazo(texto):
    """'08/12/2026' -> fim do dia, horário local."""
    m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", (texto or "").strip())
    if not m:
        return None
    d, mes, a = map(int, m.groups())
    return int(time.mktime((a, mes, d, 23, 59, 0, 0, 0, -1)))


def importar(banco, dados):
    """Recebe 1 pedido montado pela extensão: número, rastreio, itens e o PDF da etiqueta (base64)."""
    sn = str(dados.get("order_sn") or "").strip().upper()
    if not SN_VALIDO.match(sn):
        raise ValueError("número de pedido inválido")
    rastreio = str(dados.get("rastreio") or "").strip().upper() or None
    pdf = base64.b64decode(dados.get("pdf_base64") or "", validate=True)
    if pdf[:4] != b"%PDF":
        raise ValueError("etiqueta não é PDF")
    itens = [{"nome": str(i.get("nome") or "")[:200], "variacao": str(i.get("variacao") or "")[:100],
              "sku": str(i.get("sku") or "")[:60], "qtd": int(i.get("qtd") or 1)}
             for i in (dados.get("itens") or [])][:50]
    nova_situacao = db.ETIQUETA_PRONTA if dados.get("imprimir_no_raspberry") else db.IMPRESSO

    config.preparar_pastas()
    destino = config.PASTA_ETIQUETAS / f"{sn}.pdf"
    existente = banco.pedido(sn)
    if existente and existente["situacao"] in (db.EMBALADO, db.ENVIADO, db.CANCELADO):
        # nunca "desembala" nem ressuscita pedido: só avisa
        return {"order_sn": sn, "resultado": existente["situacao"]}
    if existente and existente["rastreio"] and rastreio and existente["rastreio"] != rastreio:
        raise ValueError(f"rastreio diferente do já registrado ({existente['rastreio']})")
    destino.write_bytes(pdf)
    campos = dict(rastreio=rastreio, etiqueta=str(destino), itens=json.dumps(itens, ensure_ascii=False),
                  situacao=nova_situacao, erro=None)
    prazo = _prazo(dados.get("envio_previsto"))
    if prazo:
        campos["enviar_ate"] = prazo
    if existente:
        banco.atualizar(sn, **campos)
        banco.evento(sn, "reimportado", rastreio)
        return {"order_sn": sn, "resultado": "atualizado"}
    agora = int(time.time())
    banco.executar("INSERT INTO pedidos (order_sn, status_shopee, criado_em, atualizado_em) VALUES (?,?,?,?)",
                   (sn, "MANUAL", agora, agora))
    banco.atualizar(sn, **campos)
    banco.evento(sn, "importado", rastreio)
    return {"order_sn": sn, "resultado": "novo"}


def coleta(banco):
    """O motorista levou tudo: os embalados viram enviados."""
    agora = int(time.time())
    sns = [p["order_sn"] for p in banco.todos("SELECT order_sn FROM pedidos WHERE situacao = ?", (db.EMBALADO,))]
    for sn in sns:
        banco.atualizar(sn, situacao=db.ENVIADO, enviado_em=agora)
        banco.evento(sn, "coletado")
    return len(sns)
