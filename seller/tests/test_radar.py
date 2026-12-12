import hashlib
import json

import pytest

from nova_seller import db, radar


class AfiliadosFalso:
    def __init__(self):
        self.vendas = {"porta ampolas": [("1", "Porta Ampolas Organizador Salão Kit 10", "Loja A", 1000),
                                         ("2", "Porta Ampolas Suporte Cabeleireiro", "Nova-Tecnologia", 300)]}
        self.falhar = set()

    def buscar(self, termo, limite=50):
        if termo in self.falhar:
            raise RuntimeError("fora do ar")
        return [{"itemId": i, "shopId": "9", "productName": n, "shopName": loja, "priceMin": "19.9",
                 "sales": v, "ratingStar": "4.8", "productLink": "https://s.shopee.com.br/x", "imageUrl": ""}
                for i, n, loja, v in self.vendas.get(termo, [])]


@pytest.fixture
def banco(tmp_path):
    b = db.Banco(tmp_path / "t.db")
    radar.preparar(b)
    for t in radar.termos(b):
        if t["termo"] != "porta ampolas":
            radar.vigiar(b, t["termo"], ativo=False)
    return b


def test_relatorio_vendas_por_dia_palavras_e_posicao(banco):
    cli = AfiliadosFalso()
    radar.varrer(banco, cli, agora=1_000_000, pausa=0)
    r = radar.relatorio(banco, "Nova-Tecnologia")
    o = r["oportunidades"][0]
    assert o["vendas_por_dia"] is None and o["demanda"] == 1300 and o["minha_posicao"] == 2
    assert "ampolas" in o["palavras"]

    cli.vendas["porta ampolas"] = [("1", "Porta Ampolas Organizador Salão Kit 10", "Loja A", 1100),
                                   ("2", "Porta Ampolas Suporte Cabeleireiro", "Nova-Tecnologia", 320)]
    radar.varrer(banco, cli, agora=1_000_000 + 2 * 86400, pausa=0)
    r = radar.relatorio(banco, "Nova-Tecnologia")
    assert r["oportunidades"][0]["vendas_por_dia"] == 60.0  # (100 + 20) / 2 dias
    assert r["em_alta"][0]["por_dia"] == 50.0
    assert [c["loja"] for c in r["concorrentes"]] == ["Loja A"]  # nossa loja não conta como concorrente


def test_termo_com_erro_nao_para_os_outros(banco):
    radar.vigiar(banco, "Suporte Alexa!")
    cli = AfiliadosFalso()
    cli.falhar.add("suporte alexa")
    r = radar.varrer(banco, cli, pausa=0)
    assert r["produtos"] == 2 and "suporte alexa" in r["erros"]
    with pytest.raises(ValueError):
        radar.vigiar(banco, "x")


def test_assinatura_afiliados(monkeypatch):
    enviado = {}

    class Resp:
        def raise_for_status(self): pass
        def json(self): return {"data": {"productOfferV2": {"nodes": []}}}

    def post(url, data, timeout, headers):
        enviado.update(data=data.decode(), auth=headers["Authorization"])
        return Resp()

    monkeypatch.setattr(radar.requests, "post", post)
    monkeypatch.setattr(radar.time, "time", lambda: 1700000000)
    assert radar.Afiliados("123", "seg").buscar("chaveiro") == []
    esperado = hashlib.sha256(("123" + "1700000000" + enviado["data"] + "seg").encode()).hexdigest()
    assert enviado["auth"] == f"SHA256 Credential=123, Timestamp=1700000000, Signature={esperado}"
    assert json.loads(enviado["data"])["variables"]["sortType"] == 2
