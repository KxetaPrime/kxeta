"""Servidor web: painel da bancada, bipagem, etiquetas para o Raspberry e autorização da loja.

Rodar:  uvicorn nova_seller.app:app --host 0.0.0.0 --port 8000
"""

import json
import logging
import threading
import time
import urllib.parse
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse

from . import config, db, manual, radar
from .fluxo import Fluxo, bipar
from .shopee import Shopee

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("app")

AQUI = Path(__file__).parent
config.preparar_pastas()
banco = db.Banco()
estado = {"ultimo_ciclo": None, "erro_shopee": None, "modo": "api", "ultima_importacao": None}

try:
    shopee = Shopee(db.Tokens(banco))
except RuntimeError:
    shopee = None  # sem chaves da Shopee: modo manual, os pedidos chegam pela extensão
    estado["modo"] = "manual"

radar.preparar(banco)
try:
    afiliados = radar.Afiliados(config.AFF_APP_ID, config.AFF_SECRET)
except RuntimeError:
    afiliados = None  # sem chaves de afiliado: o radar fica desligado
estado["radar"] = {"ligado": bool(afiliados), "ultima": None, "erros": {}}

app = FastAPI(title="Nova Prime Seller")
# a extensão Etiqueta Bonita (chrome-extension://...) manda os pedidos para cá
app.add_middleware(CORSMiddleware, allow_origin_regex=r"chrome-extension://[a-z]{32}",
                   allow_methods=["GET", "POST"], allow_headers=["X-Token", "Content-Type"])


def _checar_token(token):
    if not config.TOKEN_AGENTE:
        raise HTTPException(500, "Defina SELLER_TOKEN_AGENTE no servidor.")
    if token != config.TOKEN_AGENTE:
        raise HTTPException(401, "token inválido")


# ---------- ciclo em segundo plano ----------
def _rodar_ciclos():
    fluxo = Fluxo(shopee, banco)
    while True:
        try:
            if db.Tokens(banco).ler():
                n = fluxo.ciclo()
                estado.update(ultimo_ciclo=int(time.time()), erro_shopee=None)
                log.info("ciclo ok, %s pedidos conferidos", n)
            else:
                estado["erro_shopee"] = "Loja ainda não autorizada: abra /autorizar"
        except Exception as e:  # o ciclo nunca pode morrer
            estado["erro_shopee"] = str(e)[:200]
            log.exception("erro no ciclo")
        time.sleep(config.INTERVALO_CONSULTA)


def _rodar_radar():
    while True:
        ultima = (banco.um("SELECT MAX(quando) q FROM radar_fotos") or {}).get("q") or 0
        espera = ultima + config.RADAR_HORAS * 3600 - time.time()
        if espera > 0:
            time.sleep(min(espera, 3600))
            continue
        try:
            r = radar.varrer(banco, afiliados)
            estado["radar"].update(ultima=r["quando"], erros=r["erros"])
            log.info("radar: %s produtos, %s termos com erro", r["produtos"], len(r["erros"]))
        except Exception:
            log.exception("erro no radar")
            time.sleep(600)


@app.on_event("startup")
def _iniciar():
    if shopee:
        threading.Thread(target=_rodar_ciclos, daemon=True).start()
    if afiliados:
        threading.Thread(target=_rodar_radar, daemon=True).start()


# ---------- painel ----------
@app.get("/", response_class=HTMLResponse)
def painel():
    return (AQUI / "painel.html").read_text(encoding="utf-8")


def _inicio_do_dia(dias_atras=0):
    t = time.localtime()
    return int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday - dias_atras, 0, 0, 0, 0, 0, -1)))


@app.get("/api/painel")
def dados_painel():
    agora = int(time.time())
    hoje = _inicio_do_dia()
    a_embalar = banco.todos(
        "SELECT order_sn, situacao, enviar_ate, itens, erro, rastreio FROM pedidos"
        " WHERE situacao IN (?,?,?,?) ORDER BY enviar_ate",
        (db.NOVO, db.ETIQUETA_PRONTA, db.IMPRESSO, db.ERRO))
    limite_urgente = agora + config.HORAS_URGENTE * 3600
    for p in a_embalar:
        p["itens"] = json.loads(p["itens"] or "[]")
        p["urgente"] = bool(p["enviar_ate"] and p["enviar_ate"] <= limite_urgente)
    vendas_hoje = banco.um(
        "SELECT COUNT(*) n, COALESCE(SUM(total),0) total FROM pedidos WHERE criado_em >= ? AND situacao != ?",
        (hoje, db.CANCELADO))
    por_dia = []
    for d in range(6, -1, -1):
        ini, fim = _inicio_do_dia(d), _inicio_do_dia(d - 1)
        linha = banco.um("SELECT COUNT(*) n FROM pedidos WHERE criado_em >= ? AND criado_em < ? AND situacao != ?",
                         (ini, fim, db.CANCELADO))
        por_dia.append({"dia": time.strftime("%d/%m", time.localtime(ini)), "pedidos": linha["n"]})
    contagem = {}
    for p in banco.todos("SELECT itens FROM pedidos WHERE criado_em >= ? AND situacao != ?", (hoje, db.CANCELADO)):
        for i in json.loads(p["itens"] or "[]"):
            contagem[i["nome"]] = contagem.get(i["nome"], 0) + (i.get("qtd") or 1)
    cancelados_atencao = banco.todos(
        "SELECT order_sn FROM pedidos p WHERE situacao = ? AND EXISTS (SELECT 1 FROM eventos e"
        " WHERE e.order_sn = p.order_sn AND e.tipo = 'embalado') AND atualizado_em >= ?", (db.CANCELADO, hoje))
    return {
        "agora": agora,
        "a_embalar": a_embalar,
        "contagem": {
            "a_embalar": len(a_embalar),
            "urgentes": sum(p["urgente"] for p in a_embalar),
            "erros": sum(p["situacao"] == db.ERRO for p in a_embalar),
            "embalados": banco.um("SELECT COUNT(*) n FROM pedidos WHERE situacao = ?", (db.EMBALADO,))["n"],
            "enviados_hoje": banco.um("SELECT COUNT(*) n FROM pedidos WHERE situacao = ? AND enviado_em >= ?",
                                      (db.ENVIADO, hoje))["n"],
        },
        "hoje": {
            "pedidos": vendas_hoje["n"],
            "faturamento": round(vendas_hoje["total"], 2),
            "ticket": round(vendas_hoje["total"] / vendas_hoje["n"], 2) if vendas_hoje["n"] else 0,
            "mais_vendido": max(contagem, key=contagem.get) if contagem else None,
        },
        "por_dia": por_dia,
        "cancelados_embalados": [c["order_sn"] for c in cancelados_atencao],
        "sistema": {"ultimo_ciclo": estado["ultimo_ciclo"], "erro": estado["erro_shopee"],
                    "ambiente": config.AMBIENTE, "modo": estado["modo"],
                    "ultima_importacao": estado["ultima_importacao"]},
    }


@app.post("/api/bipar")
async def api_bipar(request: Request, x_token: str = Header(None)):
    _checar_token(x_token)
    corpo = await request.json()
    return bipar(banco, corpo.get("codigo"))


@app.get("/api/saude")
def saude(x_token: str = Header(None)):
    _checar_token(x_token)
    return {"ok": True, "modo": estado["modo"]}


@app.post("/api/importar")
async def importar(request: Request, x_token: str = Header(None)):
    _checar_token(x_token)
    try:
        r = manual.importar(banco, await request.json())
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    estado["ultima_importacao"] = int(time.time())
    return r


@app.post("/api/coleta")
def api_coleta(x_token: str = Header(None)):
    _checar_token(x_token)
    return {"enviados": manual.coleta(banco)}


# ---------- radar de oportunidades ----------
@app.get("/radar", response_class=HTMLResponse)
def pagina_radar():
    return (AQUI / "radar.html").read_text(encoding="utf-8")


@app.get("/api/radar")
def api_radar():
    r = radar.relatorio(banco, config.MINHA_LOJA)
    r["ligado"] = estado["radar"]["ligado"]
    r["erros"] = estado["radar"]["erros"]
    r["termos"] = radar.termos(banco, ativos=False)
    return r


@app.post("/api/radar/termos")
async def api_radar_termo(request: Request, x_token: str = Header(None)):
    _checar_token(x_token)
    corpo = await request.json()
    try:
        termo = radar.vigiar(banco, corpo.get("termo", ""), bool(corpo.get("ativo", True)))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"termo": termo}


@app.post("/api/radar/varrer")
def api_radar_varrer(x_token: str = Header(None)):
    _checar_token(x_token)
    if not afiliados:
        raise HTTPException(400, "Radar desligado: faltam SHOPEE_AFF_APP_ID e SHOPEE_AFF_SECRET.")
    r = radar.varrer(banco, afiliados)
    estado["radar"].update(ultima=r["quando"], erros=r["erros"])
    return r


@app.get("/codigos", response_class=HTMLResponse)
def codigos():
    return (AQUI / "codigos.html").read_text(encoding="utf-8")


@app.post("/api/pedidos/{order_sn}/tentar-de-novo")
def tentar_de_novo(order_sn: str, x_token: str = Header(None)):
    _checar_token(x_token)
    banco.atualizar(order_sn, situacao=db.NOVO, tentativas=0, erro=None)
    return {"ok": True}


# ---------- etiquetas (Raspberry) ----------
@app.get("/api/etiquetas/pendentes")
def etiquetas_pendentes(x_token: str = Header(None)):
    _checar_token(x_token)
    return banco.todos("SELECT order_sn, etiqueta, enviar_ate FROM pedidos WHERE situacao = ? ORDER BY enviar_ate",
                       (db.ETIQUETA_PRONTA,))


@app.get("/api/etiquetas/{order_sn}/arquivo")
def etiqueta_arquivo(order_sn: str, x_token: str = Header(None)):
    _checar_token(x_token)
    p = banco.pedido(order_sn)
    if not p or not p["etiqueta"]:
        raise HTTPException(404, "sem etiqueta")
    caminho = Path(p["etiqueta"]).resolve()
    if config.PASTA_ETIQUETAS.resolve() not in caminho.parents:
        raise HTTPException(400, "caminho inválido")
    return FileResponse(caminho, filename=caminho.name)


@app.post("/api/etiquetas/{order_sn}/impresso")
def etiqueta_impressa(order_sn: str, x_token: str = Header(None)):
    _checar_token(x_token)
    p = banco.pedido(order_sn)
    if p and p["situacao"] == db.ETIQUETA_PRONTA:
        banco.atualizar(order_sn, situacao=db.IMPRESSO)
        banco.evento(order_sn, "impresso")
    return {"ok": True}


@app.post("/api/imprimir-de-novo/{order_sn}")
def reimprimir(order_sn: str, x_token: str = Header(None)):
    _checar_token(x_token)
    p = banco.pedido(order_sn)
    if not p or not p["etiqueta"]:
        raise HTTPException(404, "sem etiqueta")
    banco.atualizar(order_sn, situacao=db.ETIQUETA_PRONTA)
    return {"ok": True}


# ---------- autorização da loja ----------
PAGINA_AUTORIZAR = """<!doctype html><meta charset=utf-8><title>Autorizar loja</title>
<style>body{{font-family:sans-serif;max-width:720px;margin:40px auto;padding:0 16px}}
input{{width:100%;padding:8px}}button{{padding:10px 18px;margin-top:10px}}</style>
<h1>Autorizar a loja na Shopee</h1>
<p>1. <a href="{link}" target="_blank">Clique aqui e autorize com o login da loja</a>.</p>
<p>2. A Shopee vai abrir <code>{redirect}</code> (a página pode não existir, não tem problema).
Copie o endereço inteiro da barra do navegador e cole abaixo:</p>
<form method=post><input name=url placeholder="https://kxetaprime.github.io/?code=...&shop_id=...">
<button>Concluir autorização</button></form><p>{msg}</p>"""


@app.get("/autorizar", response_class=HTMLResponse)
def autorizar_pagina(msg: str = ""):
    if not shopee:
        return f"<p>{estado['erro_shopee']}</p>"
    return PAGINA_AUTORIZAR.format(link=shopee.link_autorizacao(), redirect=config.REDIRECT_URL, msg=msg)


@app.post("/autorizar", response_class=HTMLResponse)
async def autorizar_concluir(request: Request):
    corpo = urllib.parse.parse_qs((await request.body()).decode())
    url = (corpo.get("url") or [""])[0]
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    code, shop_id = (q.get("code") or [None])[0], (q.get("shop_id") or [None])[0]
    if not code or not shop_id:
        return autorizar_pagina("Não achei code e shop_id nesse endereço. Copie o endereço inteiro.")
    try:
        shopee.trocar_code(code, shop_id)
    except Exception as e:
        return autorizar_pagina(f"A Shopee recusou: {e}")
    return autorizar_pagina(f"Loja {shop_id} autorizada! Os pedidos começam a chegar no próximo ciclo.")
