#!/usr/bin/env python3
"""Teste do Nova Prime Seller no sandbox da Shopee, em 3 comandos.

Use as chaves de TESTE nas variáveis SHOPEE_TEST_PARTNER_ID e SHOPEE_TEST_PARTNER_KEY.
Nenhuma chave ou token é mostrado na tela.

    python3 sandbox_teste.py link                 # 1. gera o link de autorização
    python3 sandbox_teste.py token "URL-COPIADA"  # 2. troca o code pelo token
    python3 sandbox_teste.py produto              # (se a loja não tem produto) cria "Produto Teste Nova"
    python3 sandbox_teste.py ciclo                # 3. lista pedidos, organiza envio e baixa etiqueta

O comando "produto" existe porque o Seller Center do sandbox não deixa subir foto.
Ele aceita --categoria ID para forçar a categoria.

Os dados do teste ficam em ~/nova-seller-sandbox (separados da loja real).
"""

import os
import struct
import sys
import urllib.parse
import zlib
from pathlib import Path

os.environ["SHOPEE_AMBIENTE"] = "test"
os.environ.setdefault("SELLER_PASTA_DADOS", str(Path.home() / "nova-seller-sandbox"))

from nova_seller import config, db  # noqa: E402  (precisa vir depois das variáveis)
from nova_seller.fluxo import Fluxo  # noqa: E402
from nova_seller.shopee import ErroShopee, Shopee  # noqa: E402


def checar_chaves():
    faltam = [n for n in ("SHOPEE_TEST_PARTNER_ID", "SHOPEE_TEST_PARTNER_KEY") if not os.environ.get(n)]
    if faltam:
        sys.exit("Faltam as variáveis: " + ", ".join(faltam))
    print("Chaves de teste: OK (valores não exibidos)")


def _png(lado=600, cor=(30, 91, 216)):
    """PNG quadrado de uma cor só, sem precisar de biblioteca de imagem."""
    def bloco(tipo, dados):
        return struct.pack(">I", len(dados)) + tipo + dados + struct.pack(">I", zlib.crc32(tipo + dados))
    linha = b"\x00" + bytes(cor) * lado
    return (b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", struct.pack(">IIBBBBB", lado, lado, 8, 2, 0, 0, 0))
            + bloco(b"IDAT", zlib.compress(linha * lado)) + bloco(b"IEND", b""))


def _categoria(shopee):
    """Uma categoria final (sem filhas), de preferência de chaveiro."""
    cats = shopee._loja("GET", "/api/v2/product/get_category", params={"language": "pt-br"})["category_list"]
    folhas = [c for c in cats if not c.get("has_children")]
    for palavra in ("chaveiro", "acessório", "decora"):
        for c in folhas:
            nome = (c.get("display_category_name") or c.get("original_category_name") or "").lower()
            if palavra in nome:
                return c["category_id"], nome
    c = folhas[0]
    return c["category_id"], c.get("display_category_name") or c.get("original_category_name")


def _atributos(shopee, categoria_id):
    """Preenche só os atributos obrigatórios: primeiro valor da lista ou um texto genérico."""
    resp = shopee._loja("GET", "/api/v2/product/get_attribute_tree",
                        params={"category_id_list": categoria_id, "language": "pt-br"})
    arvore = (resp.get("list") or [{}])[0].get("attribute_tree") or []
    saida = []
    for a in arvore:
        if not a.get("mandatory"):
            continue
        valores = a.get("attribute_value_list") or []
        if valores:
            valor = {"value_id": valores[0]["value_id"]}
        else:
            valor = {"value_id": 0, "original_value_name": "Genérico"}
        saida.append({"attribute_id": a["attribute_id"], "attribute_value_list": [valor]})
    return saida


def criar_produto(shopee):
    if "--categoria" in sys.argv:
        categoria_id = int(sys.argv[sys.argv.index("--categoria") + 1])
        nome_cat = "informada"
    else:
        categoria_id, nome_cat = _categoria(shopee)
    print(f"Categoria: {categoria_id} ({nome_cat})")

    canais = shopee._loja("GET", "/api/v2/logistics/get_channel_list").get("logistics_channel_list") or []
    ativos = [c for c in canais if c.get("enabled")]
    print("Canais de envio ativos: " + (", ".join(
        f"{c['logistics_channel_id']} {c.get('logistics_channel_name', '')}" for c in ativos) or "nenhum"))
    if not ativos:
        sys.exit("A loja de teste não tem canal de envio ativo. Ative um no Seller Center do sandbox.")

    image_id = shopee.subir_imagem(_png(), "produto-teste.png")
    print("Foto enviada pela API.")

    corpo = {
        "item_name": "Produto Teste Nova",
        "description": "Produto criado para testar o Nova Prime Seller no sandbox da Shopee.",
        "original_price": 50.0,
        "seller_stock": [{"stock": 10}],
        "weight": 0.5,
        "dimension": {"package_length": 10, "package_width": 10, "package_height": 5},
        "item_status": "NORMAL",
        "condition": "NEW",
        "category_id": categoria_id,
        "image": {"image_id_list": [image_id]},
        "brand": {"brand_id": 0, "original_brand_name": "NoBrand"},
        "attribute_list": _atributos(shopee, categoria_id),
        "logistic_info": [{"logistic_id": c["logistics_channel_id"], "enabled": True, "is_free": False}
                          for c in ativos],
    }
    try:
        resp = shopee._loja("POST", "/api/v2/product/add_item", corpo=corpo)
    except ErroShopee as e:
        sys.exit(f"A Shopee recusou o produto: {e}\nMe mande esta mensagem para eu ajustar.")
    print(f"Produto criado! item_id = {resp.get('item_id')}")
    print("Agora vá em Console > Tools > Test Order > Create Test Order.")


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("link", "token", "produto", "ciclo"):
        sys.exit(__doc__)
    checar_chaves()
    config.preparar_pastas()
    banco = db.Banco()
    shopee = Shopee(db.Tokens(banco))
    cmd = sys.argv[1]

    if cmd == "link":
        print("\nAbra este link, entre com a loja de TESTE e autorize:\n")
        print(shopee.link_autorizacao())
        print("\nO link vale por 5 minutos. Depois copie o endereço que abrir (com code e shop_id).")
        return

    if cmd == "token":
        if len(sys.argv) < 3:
            sys.exit('Use: python3 sandbox_teste.py token "https://kxetaprime.github.io/?code=...&shop_id=..."')
        q = urllib.parse.parse_qs(urllib.parse.urlparse(sys.argv[2].strip()).query)
        code, shop_id = (q.get("code") or [None])[0], (q.get("shop_id") or [None])[0]
        if not code or not shop_id:
            sys.exit("Não achei code e shop_id nesse endereço.")
        shopee.trocar_code(code, shop_id)
        print(f"Token obtido e salvo para a loja {shop_id} (valor não exibido).")
        return

    if cmd == "produto":
        criar_produto(shopee)
        return

    # ciclo
    fluxo = Fluxo(shopee, banco)
    try:
        n = fluxo.sincronizar()
    except ErroShopee as e:
        sys.exit(f"ERRO ao listar pedidos: {e}")
    print(f"Pedidos encontrados (últimos 15 dias): {n}")
    for p in banco.todos("SELECT order_sn, status_shopee, situacao FROM pedidos ORDER BY criado_em DESC"):
        print(f"  {p['order_sn']}  status Shopee={p['status_shopee']}  situação={p['situacao']}")
    if not n:
        print("\nNenhum pedido. Crie um pedido de teste no sandbox e rode o ciclo de novo.")
        return

    fluxo.processar_novos()
    print("\nResultado:")
    for p in banco.todos("SELECT order_sn, situacao, rastreio, tipo_documento, etiqueta, erro FROM pedidos"):
        linha = f"  {p['order_sn']}: {p['situacao']}"
        if p["rastreio"]:
            linha += f" | rastreio {p['rastreio']}"
        if p["etiqueta"]:
            linha += f" | {p['tipo_documento']} -> {p['etiqueta']}"
        if p["erro"]:
            linha += f" | ERRO: {p['erro']}"
        print(linha)


if __name__ == "__main__":
    main()
