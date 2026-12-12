"""Radar de oportunidades: olha a Shopee pela API de Afiliados e diz o que está vendendo.

A cada varredura ele busca, para cada termo vigiado, os produtos mais vendidos e guarda
uma "foto" (vendas acumuladas, preço, loja). Comparando duas fotos ele calcula quantas
unidades cada produto vendeu por dia. Com isso o relatório mostra:

- termos com mais demanda (e se um vendedor só domina a busca);
- produtos em alta (que mais venderam por dia entre as duas últimas fotos);
- palavras que aparecem nos títulos de quem mais vende;
- concorrentes que mais aparecem nos nossos termos;
- a posição da nossa loja em cada busca;
- termos novos descobertos nos títulos de quem vende bem (para aprovar ou não).
"""

import hashlib
import json
import re
import statistics
import time
import unicodedata

import requests

ENDPOINT = "https://open-api.affiliate.shopee.com.br/graphql"
MAIS_VENDIDOS = 2  # sortType da productOfferV2

CONSULTA = """
query Busca($keyword: String, $sortType: Int, $page: Int, $limit: Int) {
  productOfferV2(keyword: $keyword, sortType: $sortType, page: $page, limit: $limit) {
    nodes { itemId shopId productName shopName priceMin priceMax sales ratingStar productLink imageUrl }
  }
}
"""

# Nichos que dá para imprimir em 3D rápido. O radar começa vigiando estes.
TERMOS_PADRAO = [
    "porta ampolas", "chaveiro nossa senhora aparecida", "chaveiro sao bento",
    "lembrancinha batizado", "lembrancinha primeira comunhao", "lembrancinha religiosa",
    "organizador de esmaltes", "porta pinceis maquiagem", "suporte secador de cabelo",
    "suporte prancha de cabelo", "suporte capsulas cafe", "suporte alexa echo dot",
    "suporte controle videogame", "suporte headset", "porta chaves parede",
    "organizador de mesa", "porta lapis", "marca pagina", "porta saquinho pet",
    "organizador de cabos", "suporte celular mesa", "porta temperos",
    "organizador de gaveta", "porta escova de dente", "suporte tampa panela",
    "porta bombom lembrancinha", "porta algodao", "suporte bone parede",
]

ESQUEMA = """
CREATE TABLE IF NOT EXISTS radar_termos (
    termo TEXT PRIMARY KEY, origem TEXT, ativo INTEGER DEFAULT 1, criado_em INTEGER
);
CREATE TABLE IF NOT EXISTS radar_fotos (
    quando INTEGER, termo TEXT, posicao INTEGER, item_id TEXT, shop_id TEXT, nome TEXT, loja TEXT,
    preco REAL, vendas INTEGER, nota REAL, link TEXT, imagem TEXT
);
CREATE INDEX IF NOT EXISTS idx_radar_termo ON radar_fotos(termo, quando);
CREATE INDEX IF NOT EXISTS idx_radar_item ON radar_fotos(item_id, quando);
"""

PALAVRAS_VAZIAS = set("""
a o e de da do das dos para pra com em no na nos nas um uma kit unidade unidades und un
cm mm x 1 2 3 4 5 6 10 12 20 30 50 100 por sem ou the and of
""".split())


def normalizar(texto):
    sem_acento = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", sem_acento.lower())).strip()


def palavras(titulo):
    return [p for p in normalizar(titulo).split() if p not in PALAVRAS_VAZIAS and len(p) > 1]


class Afiliados:
    """Cliente da API de Afiliados (assinatura SHA256 de app_id + timestamp + payload + secret)."""

    def __init__(self, app_id, secret):
        if not app_id or not secret:
            raise RuntimeError("Defina SHOPEE_AFF_APP_ID e SHOPEE_AFF_SECRET.")
        self.app_id, self.secret = str(app_id), secret

    def buscar(self, termo, limite=50):
        payload = json.dumps({"query": CONSULTA, "variables": {
            "keyword": termo, "sortType": MAIS_VENDIDOS, "page": 1, "limit": limite}}, separators=(",", ":"))
        ts = str(int(time.time()))
        assinatura = hashlib.sha256((self.app_id + ts + payload + self.secret).encode()).hexdigest()
        r = requests.post(ENDPOINT, data=payload.encode(), timeout=30, headers={
            "Content-Type": "application/json",
            "Authorization": f"SHA256 Credential={self.app_id}, Timestamp={ts}, Signature={assinatura}"})
        r.raise_for_status()
        dados = r.json()
        if dados.get("errors"):
            raise RuntimeError(json.dumps(dados["errors"], ensure_ascii=False)[:300])
        return dados["data"]["productOfferV2"]["nodes"]


def preparar(banco):
    with banco.trava:
        banco.con.executescript(ESQUEMA)
    if not banco.um("SELECT 1 FROM radar_termos LIMIT 1"):
        agora = int(time.time())
        for t in TERMOS_PADRAO:
            banco.executar("INSERT OR IGNORE INTO radar_termos VALUES (?,?,1,?)", (t, "padrao", agora))


def termos(banco, ativos=True):
    sql = "SELECT termo, origem, ativo FROM radar_termos" + (" WHERE ativo = 1" if ativos else "")
    return banco.todos(sql + " ORDER BY termo")


def vigiar(banco, termo, ativo=True, origem="manual"):
    termo = normalizar(termo)
    if len(termo) < 3:
        raise ValueError("termo muito curto")
    banco.executar("INSERT INTO radar_termos VALUES (?,?,?,?) ON CONFLICT(termo) DO UPDATE SET ativo = ?",
                   (termo, origem, int(ativo), int(time.time()), int(ativo)))
    return termo


def varrer(banco, cliente, limite=50, agora=None, pausa=1.0):
    """Tira uma foto de cada termo vigiado. Um termo com erro não para os outros."""
    agora = agora or int(time.time())
    salvos, erros = 0, {}
    for i, t in enumerate(termos(banco)):
        if i and pausa:
            time.sleep(pausa)  # não martelar a API
        try:
            nodes = cliente.buscar(t["termo"], limite)
        except Exception as e:
            erros[t["termo"]] = str(e)[:200]
            continue
        for pos, n in enumerate(nodes, 1):
            banco.executar(
                "INSERT INTO radar_fotos VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (agora, t["termo"], pos, str(n.get("itemId")), str(n.get("shopId")), n.get("productName"),
                 n.get("shopName"), _num(n.get("priceMin")), int(_num(n.get("sales"))), _num(n.get("ratingStar")),
                 n.get("productLink"), n.get("imageUrl")))
            salvos += 1
    return {"quando": agora, "produtos": salvos, "erros": erros}


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _ultimas_fotos(banco, termo):
    qs = [r["quando"] for r in banco.todos(
        "SELECT DISTINCT quando FROM radar_fotos WHERE termo = ? ORDER BY quando DESC LIMIT 2", (termo,))]
    atual = banco.todos("SELECT * FROM radar_fotos WHERE termo = ? AND quando = ? ORDER BY posicao",
                        (termo, qs[0])) if qs else []
    anterior = banco.todos("SELECT * FROM radar_fotos WHERE termo = ? AND quando = ?",
                           (termo, qs[1])) if len(qs) > 1 else []
    return atual, anterior


def relatorio(banco, minha_loja="", top=20):
    minha = normalizar(minha_loja)
    por_termo, em_alta, lojas, vistos = [], {}, {}, set()
    contagem_bigramas = {}
    for t in termos(banco):
        atual, anterior = _ultimas_fotos(banco, t["termo"])
        if not atual:
            por_termo.append({"termo": t["termo"], "sem_dados": True})
            continue
        topo = atual[:top]
        demanda = sum(p["vendas"] for p in topo)
        lider = max((p["vendas"] for p in topo), default=0)
        antes = {p["item_id"]: p for p in anterior}
        dias = (atual[0]["quando"] - anterior[0]["quando"]) / 86400 if anterior else 0
        por_dia = 0.0
        for p in atual:
            velho = antes.get(p["item_id"])
            if velho and dias >= 0.5:
                v = max(0, p["vendas"] - velho["vendas"]) / dias
                por_dia += v if p in topo else 0
                if p["item_id"] not in em_alta or em_alta[p["item_id"]]["por_dia"] < v:
                    em_alta[p["item_id"]] = {"nome": p["nome"], "loja": p["loja"], "preco": p["preco"],
                                             "link": p["link"], "imagem": p["imagem"], "termo": t["termo"],
                                             "por_dia": round(v, 1), "vendas": p["vendas"]}
        pesos = {}
        for p in topo:
            ws = palavras(p["nome"])
            for w in set(ws):
                pesos[w] = pesos.get(w, 0) + p["vendas"]
            for b in {" ".join(ws[i:i + 2]) for i in range(len(ws) - 1)}:
                contagem_bigramas[b] = contagem_bigramas.get(b, 0) + p["vendas"]
            if (p["item_id"], t["termo"]) not in vistos:
                vistos.add((p["item_id"], t["termo"]))
                lj = lojas.setdefault(p["loja"] or "?", {"loja": p["loja"], "vendas": 0, "aparicoes": 0, "termos": set()})
                lj["vendas"] += p["vendas"]
                lj["aparicoes"] += 1
                lj["termos"].add(t["termo"])
        minha_pos = next((p["posicao"] for p in atual if minha and normalizar(p["loja"]) == minha), None)
        por_termo.append({
            "termo": t["termo"],
            "demanda": demanda,
            "vendas_por_dia": round(por_dia, 1) if anterior else None,
            "preco_mediano": round(statistics.median([p["preco"] for p in topo if p["preco"]] or [0]), 2),
            "lojas_vendendo_bem": sum(1 for p in topo if p["vendas"] >= 100),
            "dominado": bool(demanda and lider / demanda > 0.6),
            "nota_media": round(statistics.mean([p["nota"] for p in topo if p["nota"]] or [0]), 2),
            "palavras": [w for w, _ in sorted(pesos.items(), key=lambda x: -x[1])[:12]],
            "top3": [{"nome": p["nome"], "loja": p["loja"], "preco": p["preco"], "vendas": p["vendas"],
                      "link": p["link"]} for p in topo[:3]],
            "minha_posicao": minha_pos,
            "atualizado": atual[0]["quando"],
        })
    com_dados = [x for x in por_termo if not x.get("sem_dados")]
    com_dados.sort(key=lambda x: (x["vendas_por_dia"] is None, -(x["vendas_por_dia"] or 0), -x["demanda"]))
    vigiados = {t["termo"] for t in termos(banco, ativos=False)}
    sugestoes = [b for b, _ in sorted(contagem_bigramas.items(), key=lambda x: -x[1])
                 if b not in vigiados and not any(b in v or v in b for v in vigiados)][:15]
    concorrentes = sorted(lojas.values(), key=lambda x: -x["vendas"])
    concorrentes = [{**c, "termos": sorted(c["termos"])} for c in concorrentes
                    if not (minha and normalizar(c["loja"]) == minha)][:15]
    return {
        "oportunidades": com_dados,
        "sem_dados": [x["termo"] for x in por_termo if x.get("sem_dados")],
        "em_alta": sorted(em_alta.values(), key=lambda x: -x["por_dia"])[:20],
        "concorrentes": concorrentes,
        "termos_sugeridos": sugestoes,
        "ultima_varredura": (banco.um("SELECT MAX(quando) q FROM radar_fotos") or {}).get("q"),
    }
