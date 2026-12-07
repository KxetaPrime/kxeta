"""Banco SQLite: pedidos, tokens e histórico."""

import json
import sqlite3
import threading
import time

from . import config

# Situação do pedido dentro do nosso sistema (a da Shopee fica em status_shopee).
NOVO = "novo"                      # chegou, ainda sem etiqueta
ETIQUETA_PRONTA = "etiqueta_pronta"  # etiqueta baixada, esperando o Raspberry imprimir
IMPRESSO = "impresso"              # etiqueta impressa, esperando embalar
EMBALADO = "embalado"              # bipado na bancada, esperando coleta
ENVIADO = "enviado"                # a Shopee já marcou como enviado
CANCELADO = "cancelado"
ERRO = "erro"

ESQUEMA = """
CREATE TABLE IF NOT EXISTS pedidos (
    order_sn TEXT PRIMARY KEY,
    status_shopee TEXT,
    situacao TEXT NOT NULL DEFAULT 'novo',
    criado_em INTEGER,
    pago_em INTEGER,
    enviar_ate INTEGER,
    total REAL DEFAULT 0,
    transportadora TEXT,
    package_number TEXT,
    rastreio TEXT,
    tipo_documento TEXT,
    etiqueta TEXT,
    itens TEXT,
    erro TEXT,
    tentativas INTEGER DEFAULT 0,
    embalado_em INTEGER,
    enviado_em INTEGER,
    atualizado_em INTEGER
);
CREATE INDEX IF NOT EXISTS idx_situacao ON pedidos(situacao);
CREATE INDEX IF NOT EXISTS idx_rastreio ON pedidos(rastreio);
CREATE TABLE IF NOT EXISTS tokens (id INTEGER PRIMARY KEY CHECK (id = 1), dados TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS eventos (
    id INTEGER PRIMARY KEY AUTOINCREMENT, quando INTEGER, order_sn TEXT, tipo TEXT, detalhe TEXT
);
"""


class Banco:
    def __init__(self, caminho=None):
        self.caminho = str(caminho or config.BANCO)
        self.trava = threading.Lock()
        self.con = sqlite3.connect(self.caminho, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(ESQUEMA)

    def executar(self, sql, args=()):
        with self.trava:
            cur = self.con.execute(sql, args)
            self.con.commit()
            return cur

    def um(self, sql, args=()):
        with self.trava:
            linha = self.con.execute(sql, args).fetchone()
            return dict(linha) if linha else None

    def todos(self, sql, args=()):
        with self.trava:
            return [dict(l) for l in self.con.execute(sql, args).fetchall()]

    def evento(self, order_sn, tipo, detalhe=""):
        self.executar("INSERT INTO eventos (quando, order_sn, tipo, detalhe) VALUES (?,?,?,?)",
                      (int(time.time()), order_sn, tipo, str(detalhe)[:500]))

    def pedido(self, order_sn):
        return self.um("SELECT * FROM pedidos WHERE order_sn = ?", (order_sn,))

    def atualizar(self, order_sn, **campos):
        campos["atualizado_em"] = int(time.time())
        sets = ", ".join(f"{k} = ?" for k in campos)
        self.executar(f"UPDATE pedidos SET {sets} WHERE order_sn = ?", (*campos.values(), order_sn))

    def salvar_da_shopee(self, d):
        """Insere ou atualiza um pedido a partir do get_order_detail."""
        pacote = (d.get("package_list") or [{}])[0]
        itens = [{"nome": i.get("item_name"), "variacao": i.get("model_name"),
                  "sku": i.get("model_sku") or i.get("item_sku"),
                  "qtd": i.get("model_quantity_purchased", 1)} for i in d.get("item_list", [])]
        existente = self.pedido(d["order_sn"])
        agora = int(time.time())
        if existente:
            self.atualizar(d["order_sn"], status_shopee=d.get("order_status"),
                           enviar_ate=d.get("ship_by_date"), total=d.get("total_amount", 0),
                           transportadora=d.get("shipping_carrier"),
                           package_number=pacote.get("package_number") or existente["package_number"],
                           itens=json.dumps(itens, ensure_ascii=False))
        else:
            self.executar(
                "INSERT INTO pedidos (order_sn, status_shopee, criado_em, pago_em, enviar_ate, total,"
                " transportadora, package_number, itens, atualizado_em) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (d["order_sn"], d.get("order_status"), d.get("create_time"), d.get("pay_time"),
                 d.get("ship_by_date"), d.get("total_amount", 0), d.get("shipping_carrier"),
                 pacote.get("package_number"), json.dumps(itens, ensure_ascii=False), agora))
            self.evento(d["order_sn"], "chegou", d.get("order_status"))
        return self.pedido(d["order_sn"])


class Tokens:
    """Guarda os tokens da loja no banco (nunca em arquivo de código)."""

    def __init__(self, banco):
        self.banco = banco

    def ler(self):
        linha = self.banco.um("SELECT dados FROM tokens WHERE id = 1")
        return json.loads(linha["dados"]) if linha else None

    def salvar(self, dados):
        self.banco.executar("INSERT OR REPLACE INTO tokens (id, dados) VALUES (1, ?)", (json.dumps(dados),))
