#!/usr/bin/env python3
"""Teste do Nova Prime Seller no sandbox da Shopee, em 3 comandos.

Use as chaves de TESTE nas variáveis SHOPEE_TEST_PARTNER_ID e SHOPEE_TEST_PARTNER_KEY.
Nenhuma chave ou token é mostrado na tela.

    python3 sandbox_teste.py link                 # 1. gera o link de autorização
    python3 sandbox_teste.py token "URL-COPIADA"  # 2. troca o code pelo token
    python3 sandbox_teste.py ciclo                # 3. lista pedidos, organiza envio e baixa etiqueta

Os dados do teste ficam em ~/nova-seller-sandbox (separados da loja real).
"""

import os
import sys
import urllib.parse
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


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("link", "token", "ciclo"):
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
