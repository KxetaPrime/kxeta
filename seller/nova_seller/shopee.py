"""Cliente da Shopee Open Platform API v2 (só o que o sistema usa).

Métodos e caminhos conferidos na documentação oficial (open.shopee.com):
GET  order/get_order_list, order/get_order_detail,
     logistics/get_shipping_parameter, logistics/get_tracking_number
POST logistics/ship_order, logistics/get_shipping_document_parameter,
     logistics/create_shipping_document, logistics/get_shipping_document_result,
     logistics/download_shipping_document, auth/token/get, auth/access_token/get
"""

import hashlib
import hmac
import time
import urllib.parse

import requests

from . import config


class ErroShopee(RuntimeError):
    def __init__(self, caminho, erro, mensagem):
        super().__init__(f"{caminho}: {erro} {mensagem}".strip())
        self.erro = erro
        self.mensagem = mensagem


def assinar(partner_id, partner_key, caminho, timestamp, access_token="", shop_id=""):
    """HMAC-SHA256 da Shopee. Pública: id+caminho+ts. De loja: + token + shop_id."""
    base = f"{partner_id}{caminho}{timestamp}{access_token}{shop_id}"
    return hmac.new(partner_key.encode(), base.encode(), hashlib.sha256).hexdigest()


class Shopee:
    def __init__(self, tokens, partner_id=None, partner_key=None, host=None, sessao=None):
        """tokens: objeto com .ler() -> dict|None e .salvar(dict) (ver db.Tokens)."""
        self.partner_id = int(partner_id or config.PARTNER_ID or 0)
        self.partner_key = partner_key or config.PARTNER_KEY or ""
        self.host = host or config.HOST
        self.tokens = tokens
        self.http = sessao or requests.Session()
        if not self.partner_id or not self.partner_key:
            raise RuntimeError("Faltam as chaves do app Shopee nas variáveis de ambiente.")

    # ---------- autorização ----------
    def link_autorizacao(self, redirect=None):
        caminho = "/api/v2/shop/auth_partner"
        ts = int(time.time())
        sign = assinar(self.partner_id, self.partner_key, caminho, ts)
        query = urllib.parse.urlencode({
            "partner_id": self.partner_id, "timestamp": ts, "sign": sign,
            "redirect": redirect or config.REDIRECT_URL,
        })
        return f"{self.host}{caminho}?{query}"

    def _publico(self, caminho, corpo):
        ts = int(time.time())
        sign = assinar(self.partner_id, self.partner_key, caminho, ts)
        r = self.http.post(f"{self.host}{caminho}",
                           params={"partner_id": self.partner_id, "timestamp": ts, "sign": sign},
                           json=corpo, timeout=30)
        dados = r.json()
        if dados.get("error"):
            raise ErroShopee(caminho, dados.get("error"), dados.get("message"))
        return dados

    def subir_imagem(self, conteudo, nome="imagem.png", ratio="1:1"):
        """media_space/upload_image: chamada pública (sem token), multipart. Devolve o image_id."""
        caminho = "/api/v2/media_space/upload_image"
        ts = int(time.time())
        sign = assinar(self.partner_id, self.partner_key, caminho, ts)
        r = self.http.post(f"{self.host}{caminho}",
                           params={"partner_id": self.partner_id, "timestamp": ts, "sign": sign},
                           files={"image": (nome, conteudo)}, data={"scene": "normal", "ratio": ratio},
                           timeout=60)
        dados = r.json()
        if dados.get("error"):
            raise ErroShopee(caminho, dados.get("error"), dados.get("message"))
        return dados["response"]["image_info"]["image_id"]

    def trocar_code(self, code, shop_id):
        dados = self._publico("/api/v2/auth/token/get",
                              {"code": code, "shop_id": int(shop_id), "partner_id": self.partner_id})
        self._guardar(dados, int(shop_id))

    def _renovar(self, atual):
        dados = self._publico("/api/v2/auth/access_token/get", {
            "refresh_token": atual["refresh_token"], "shop_id": atual["shop_id"],
            "partner_id": self.partner_id,
        })
        self._guardar(dados, atual["shop_id"])

    def _guardar(self, dados, shop_id):
        self.tokens.salvar({
            "shop_id": shop_id,
            "access_token": dados["access_token"],
            "refresh_token": dados["refresh_token"],
            # expire_in vem em segundos (cerca de 4 h); renovamos 10 min antes.
            "expira_em": int(time.time()) + int(dados.get("expire_in", 14400)) - 600,
        })

    def _token(self):
        atual = self.tokens.ler()
        if not atual:
            raise RuntimeError("Loja ainda não autorizada. Abra /autorizar no painel.")
        if time.time() >= atual["expira_em"]:
            self._renovar(atual)
            atual = self.tokens.ler()
        return atual

    # ---------- chamadas de loja ----------
    def _loja(self, metodo, caminho, params=None, corpo=None, bruto=False):
        t = self._token()
        ts = int(time.time())
        sign = assinar(self.partner_id, self.partner_key, caminho, ts, t["access_token"], t["shop_id"])
        comuns = {"partner_id": self.partner_id, "timestamp": ts, "sign": sign,
                  "access_token": t["access_token"], "shop_id": t["shop_id"]}
        url = f"{self.host}{caminho}"
        if metodo == "GET":
            r = self.http.get(url, params={**comuns, **(params or {})}, timeout=30)
        else:
            r = self.http.post(url, params=comuns, json=corpo or {}, timeout=60)
        if bruto and not r.headers.get("Content-Type", "").startswith("application/json"):
            return r.content
        dados = r.json()
        # A Shopee devolve 200 com erro de negócio no corpo.
        if dados.get("error"):
            raise ErroShopee(caminho, dados.get("error"), dados.get("message"))
        return dados.get("response", {})

    def listar_pedidos(self, desde, ate, status=None, campo_tempo="update_time"):
        """Janela máxima de 15 dias por chamada. Pagina sozinho."""
        cursor, pedidos = "", []
        while True:
            params = {"time_range_field": campo_tempo, "time_from": int(desde), "time_to": int(ate),
                      "page_size": 100, "cursor": cursor, "response_optional_fields": "order_status"}
            if status:
                params["order_status"] = status
            resp = self._loja("GET", "/api/v2/order/get_order_list", params=params)
            pedidos += resp.get("order_list", [])
            if not resp.get("more"):
                return pedidos
            cursor = resp.get("next_cursor", "")

    def detalhes(self, order_sns):
        campos = "item_list,total_amount,package_list,shipping_carrier,pay_time"
        saida = []
        for i in range(0, len(order_sns), 50):
            resp = self._loja("GET", "/api/v2/order/get_order_detail", params={
                "order_sn_list": ",".join(order_sns[i:i + 50]),
                "response_optional_fields": campos,
            })
            saida += resp.get("order_list", [])
        return saida

    def parametros_envio(self, order_sn, package_number=None):
        params = {"order_sn": order_sn}
        if package_number:
            params["package_number"] = package_number
        return self._loja("GET", "/api/v2/logistics/get_shipping_parameter", params=params)

    def organizar_envio(self, order_sn, package_number, detalhes_envio):
        corpo = {"order_sn": order_sn, **detalhes_envio}
        if package_number:
            corpo["package_number"] = package_number
        return self._loja("POST", "/api/v2/logistics/ship_order", corpo=corpo)

    def rastreio(self, order_sn, package_number=None):
        params = {"order_sn": order_sn}
        if package_number:
            params["package_number"] = package_number
        return self._loja("GET", "/api/v2/logistics/get_tracking_number", params=params).get("tracking_number", "")

    @staticmethod
    def _item(order_sn, package_number, **extra):
        item = {"order_sn": order_sn, **extra}
        if package_number:  # A doc pede para não mandar string vazia.
            item["package_number"] = package_number
        return item

    def tipo_documento(self, order_sn, package_number=None):
        resp = self._loja("POST", "/api/v2/logistics/get_shipping_document_parameter",
                          corpo={"order_list": [self._item(order_sn, package_number)]})
        r = resp["result_list"][0]
        if r.get("fail_error"):
            raise ErroShopee("get_shipping_document_parameter", r["fail_error"], r.get("fail_message"))
        # Preferimos a térmica quando a Shopee permite; senão, a sugerida.
        if config.TIPO_ETIQUETA in (r.get("selectable_shipping_document_type") or []):
            return config.TIPO_ETIQUETA
        return r["suggest_shipping_document_type"]

    def criar_documento(self, order_sn, package_number, tracking, tipo):
        resp = self._loja("POST", "/api/v2/logistics/create_shipping_document", corpo={"order_list": [
            self._item(order_sn, package_number, tracking_number=tracking, shipping_document_type=tipo)]})
        r = resp["result_list"][0]
        if r.get("fail_error"):
            raise ErroShopee("create_shipping_document", r["fail_error"], r.get("fail_message"))

    def status_documento(self, order_sn, package_number, tipo):
        resp = self._loja("POST", "/api/v2/logistics/get_shipping_document_result", corpo={"order_list": [
            self._item(order_sn, package_number, shipping_document_type=tipo)]})
        r = resp["result_list"][0]
        if r.get("fail_error"):
            raise ErroShopee("get_shipping_document_result", r["fail_error"], r.get("fail_message"))
        return r.get("status")  # READY, PROCESSING ou FAILED

    def baixar_documento(self, order_sn, package_number, tipo):
        return self._loja("POST", "/api/v2/logistics/download_shipping_document", bruto=True, corpo={
            "shipping_document_type": tipo,
            "order_list": [self._item(order_sn, package_number)],
        })
