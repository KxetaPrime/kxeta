import hashlib
import hmac
import io
import zipfile

import pytest

from nova_seller import config, db
from nova_seller.fluxo import Fluxo, bipar
from nova_seller.shopee import assinar


def test_assinatura_loja():
    esperado = hmac.new(b"chave", b"1/api/v2/x100tok9", hashlib.sha256).hexdigest()
    assert assinar(1, "chave", "/api/v2/x", 100, "tok", 9) == esperado


class ShopeeFalsa:
    """Imita as respostas da Shopee para testar o fluxo inteiro."""

    def __init__(self, info_needed, formato="pdf"):
        self.info_needed = info_needed
        self.formato = formato
        self.status = {"A1": "READY_TO_SHIP", "B2": "CANCELLED"}
        self.organizados = []

    def listar_pedidos(self, desde, ate, status=None):
        return [{"order_sn": sn} for sn in self.status]

    def detalhes(self, sns):
        return [{"order_sn": sn, "order_status": self.status[sn], "create_time": 1, "ship_by_date": 2,
                 "total_amount": 35.9, "package_list": [{"package_number": "P" + sn}],
                 "item_list": [{"item_name": "Chaveiro", "model_name": "Azul", "model_quantity_purchased": 1}]}
                for sn in sns if sn in self.status]

    def parametros_envio(self, sn, pacote):
        return {"info_needed": self.info_needed,
                "pickup": {"address_list": [{"address_id": 7, "address_flag": ["pickup_address"],
                                             "time_slot_list": [{"pickup_time_id": "t1"}]}]},
                "dropoff": {"branch_list": [{"branch_id": 55}]}}

    def organizar_envio(self, sn, pacote, dados):
        self.organizados.append((sn, dados))
        self.status[sn] = "PROCESSED"

    def rastreio(self, sn, pacote):
        return "BR123" + sn

    def tipo_documento(self, sn, pacote):
        return "THERMAL_AIR_WAYBILL"

    def criar_documento(self, sn, pacote, rastreio, tipo):
        pass

    def status_documento(self, sn, pacote, tipo):
        return "READY"

    def baixar_documento(self, sn, pacote, tipo):
        if self.formato == "pdf":
            return b"%PDF-1.4 etiqueta"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("etiqueta.txt", "^XA^FDteste^XZ")
        return buf.getvalue()


@pytest.fixture
def banco(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PASTA_ETIQUETAS", tmp_path / "etiquetas")
    return db.Banco(tmp_path / "t.db")


@pytest.mark.parametrize("info, esperado", [
    ({"pickup": ["address_id", "pickup_time_id"]}, {"pickup": {"address_id": 7, "pickup_time_id": "t1"}}),
    ({"dropoff": ["branch_id"]}, {"dropoff": {"branch_id": 55}}),
    ({"dropoff": []}, {"dropoff": {}}),
])
def test_fluxo_organiza_e_baixa_etiqueta(banco, info, esperado):
    falsa = ShopeeFalsa(info)
    Fluxo(falsa, banco).ciclo()
    assert falsa.organizados == [("A1", esperado)]
    a1 = banco.pedido("A1")
    assert a1["situacao"] == db.ETIQUETA_PRONTA and a1["rastreio"] == "BR123A1"
    assert a1["etiqueta"].endswith(".pdf")
    assert banco.pedido("B2")["situacao"] == db.CANCELADO


def test_etiqueta_zip_com_zpl(banco):
    Fluxo(ShopeeFalsa({"dropoff": []}, formato="zip"), banco).ciclo()
    assert banco.pedido("A1")["etiqueta"].endswith(".zpl")


def test_bipar(banco):
    Fluxo(ShopeeFalsa({"dropoff": []}), banco).ciclo()
    assert bipar(banco, "BR123A1")["tipo"] == "embalado"
    assert bipar(banco, "BR123A1")["tipo"] == "repetido"
    assert bipar(banco, "B2")["tipo"] == "cancelado"
    assert bipar(banco, "XYZ999")["tipo"] == "nao_encontrado"


def test_pedido_enviado_sai_da_fila(banco):
    falsa = ShopeeFalsa({"dropoff": []})
    fluxo = Fluxo(falsa, banco)
    fluxo.ciclo()
    falsa.status["A1"] = "SHIPPED"
    fluxo.ciclo()
    assert banco.pedido("A1")["situacao"] == db.ENVIADO


def _pedido(sn="261207A18XS57E", rastreio="BR265079302449W", **extra):
    import base64
    d = {"order_sn": sn, "rastreio": rastreio, "envio_previsto": "08/12/2026",
         "itens": [{"nome": "Porta Ampolas", "variacao": "Lilás", "sku": "NP3D", "qtd": 1}],
         "pdf_base64": base64.b64encode(b"%PDF-1.4 x").decode()}
    d.update(extra)
    return d


def test_modo_manual_importa_bipa_e_coleta(banco):
    from nova_seller import manual
    assert manual.importar(banco, _pedido(imprimir_no_raspberry=True))["resultado"] == "novo"
    p = banco.pedido("261207A18XS57E")
    assert p["situacao"] == db.ETIQUETA_PRONTA and p["rastreio"] == "BR265079302449W"
    assert bipar(banco, "BR265079302449W")["tipo"] == "embalado"
    # reenviar o mesmo pedido nunca "desembala"
    assert manual.importar(banco, _pedido())["resultado"] == db.EMBALADO
    assert banco.pedido("261207A18XS57E")["situacao"] == db.EMBALADO
    r = bipar(banco, "NP-COLETA")
    assert r["tipo"] == "coleta" and "1 pedido" in r["mensagem"]
    assert banco.pedido("261207A18XS57E")["situacao"] == db.ENVIADO


def test_modo_manual_recusa_dados_errados(banco):
    from nova_seller import manual
    with pytest.raises(ValueError):
        manual.importar(banco, _pedido(sn="x'; drop"))
    with pytest.raises(ValueError):
        manual.importar(banco, _pedido(pdf_base64="aGVsbG8="))
    manual.importar(banco, _pedido())
    with pytest.raises(ValueError):  # mesmo pedido com rastreio diferente: algo está errado
        manual.importar(banco, _pedido(rastreio="BR999999999999X"))


class _Resp:
    def __init__(self, dados):
        self.dados = dados
        self.headers = {"Content-Type": "application/json"}

    def json(self):
        return self.dados


class _Http:
    def __init__(self, result):
        self.result = result

    def post(self, url, params=None, json=None, timeout=None):
        return _Resp({"response": {"result_list": [self.result]}})


class _Tok:
    def ler(self):
        return {"shop_id": 1, "access_token": "t", "refresh_token": "r", "expira_em": 9e18}


@pytest.mark.parametrize("selecionaveis,esperado", [
    (["NORMAL_AIR_WAYBILL", "THERMAL_AIR_WAYBILL"], "THERMAL_AIR_WAYBILL"),
    (["NORMAL_AIR_WAYBILL"], "NORMAL_AIR_WAYBILL"),
])
def test_prefere_etiqueta_termica(selecionaveis, esperado):
    from nova_seller.shopee import Shopee
    http = _Http({"suggest_shipping_document_type": "NORMAL_AIR_WAYBILL",
                  "selectable_shipping_document_type": selecionaveis})
    s = Shopee(_Tok(), partner_id=1, partner_key="k", host="https://x", sessao=http)
    assert s.tipo_documento("A1") == esperado


def test_sandbox_criar_produto(monkeypatch, capsys):
    import importlib.util
    import sys
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("sbx", Path(__file__).parent.parent / "sandbox_teste.py")
    sbx = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sbx)

    class F:
        enviado = None

        def _loja(self, metodo, caminho, params=None, corpo=None):
            if caminho.endswith("get_category"):
                return {"category_list": [{"category_id": 1, "has_children": True, "display_category_name": "Moda"},
                                          {"category_id": 2, "has_children": False,
                                           "display_category_name": "Chaveiros"}]}
            if caminho.endswith("get_attribute_tree"):
                return {"list": [{"attribute_tree": [
                    {"attribute_id": 9, "mandatory": True, "attribute_value_list": [{"value_id": 77}]},
                    {"attribute_id": 8, "mandatory": False}]}]}
            if caminho.endswith("get_channel_list"):
                return {"logistics_channel_list": [{"logistics_channel_id": 90003, "enabled": True},
                                                   {"logistics_channel_id": 1, "enabled": False}]}
            F.enviado = corpo
            return {"item_id": 123}

        def subir_imagem(self, conteudo, nome):
            assert conteudo[:4] == b"\x89PNG"
            return "img1"

    monkeypatch.setattr(sys, "argv", ["x", "produto"])
    sbx.criar_produto(F())
    c = F.enviado
    assert c["category_id"] == 2 and c["original_price"] == 50.0 and c["weight"] == 0.5
    assert c["seller_stock"] == [{"stock": 10}] and c["image"]["image_id_list"] == ["img1"]
    assert c["attribute_list"] == [{"attribute_id": 9, "attribute_value_list": [{"value_id": 77}]}]
    assert c["logistic_info"] == [{"logistic_id": 90003, "enabled": True, "is_free": False}]
    assert "item_id = 123" in capsys.readouterr().out
