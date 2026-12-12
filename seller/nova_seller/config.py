"""Configuração lida das variáveis de ambiente. Nenhuma chave fica no código."""

import os
from pathlib import Path


def _env(nome, padrao=None):
    valor = os.environ.get(nome)
    return valor if valor not in (None, "") else padrao


# "test" usa o sandbox da Shopee; "live" usa a loja real.
AMBIENTE = _env("SHOPEE_AMBIENTE", "test")

if AMBIENTE == "live":
    PARTNER_ID = _env("SHOPEE_PARTNER_ID")
    PARTNER_KEY = _env("SHOPEE_PARTNER_KEY")
    HOST = "https://partner.shopeemobile.com"
else:
    PARTNER_ID = _env("SHOPEE_TEST_PARTNER_ID")
    PARTNER_KEY = _env("SHOPEE_TEST_PARTNER_KEY")
    HOST = "https://openplatform.sandbox.test-stable.shopee.sg"

# Endereço para onde a Shopee devolve depois da autorização (cadastrado no app).
REDIRECT_URL = _env("SHOPEE_REDIRECT_URL", "https://kxetaprime.github.io")

PASTA_DADOS = Path(_env("SELLER_PASTA_DADOS", Path.home() / "nova-seller-dados"))
BANCO = PASTA_DADOS / "seller.db"
PASTA_ETIQUETAS = PASTA_DADOS / "etiquetas"

# Senha simples que o Raspberry usa para falar com o servidor.
TOKEN_AGENTE = _env("SELLER_TOKEN_AGENTE")

# De quanto em quanto tempo o servidor consulta a Shopee (segundos).
INTERVALO_CONSULTA = int(_env("SELLER_INTERVALO", "120"))

# Como entregar os pacotes: "auto" (o que a Shopee pedir), "pickup" (coleta) ou "dropoff" (postagem).
MODO_ENVIO = _env("SELLER_MODO_ENVIO", "auto")
NOME_REMETENTE = _env("SELLER_NOME_REMETENTE", "")

# Pedido com prazo de envio em menos de tantas horas aparece como urgente.
HORAS_URGENTE = int(_env("SELLER_HORAS_URGENTE", "24"))

# False = só lê pedidos e gera etiquetas de pedidos que já estão "organizados".
# True = também organiza o envio (ship_order) sozinho.
ORGANIZAR_ENVIO = _env("SELLER_ORGANIZAR_ENVIO", "1") == "1"


# Etiqueta preferida (usada quando a Shopee a oferece para o pacote).
TIPO_ETIQUETA = _env("SELLER_TIPO_ETIQUETA", "THERMAL_AIR_WAYBILL")


def preparar_pastas():
    PASTA_ETIQUETAS.mkdir(parents=True, exist_ok=True)


# Radar de oportunidades (API de Afiliados da Shopee).
AFF_APP_ID = _env("SHOPEE_AFF_APP_ID")
AFF_SECRET = _env("SHOPEE_AFF_SECRET")
MINHA_LOJA = _env("SELLER_MINHA_LOJA", "Nova-Tecnologia")
RADAR_HORAS = float(_env("SELLER_RADAR_HORAS", "24"))  # de quanto em quanto tempo varrer
