#!/usr/bin/env python3
"""Roda no Raspberry: busca as etiquetas prontas no servidor e manda para a impressora.

Variáveis de ambiente:
    SELLER_SERVIDOR      ex.: http://192.168.0.10:8000
    SELLER_TOKEN_AGENTE  a mesma senha configurada no servidor
    SELLER_IMPRESSORA    nome da impressora no CUPS (veja com: lpstat -p)
"""

import os
import subprocess
import sys
import tempfile
import time

import requests

SERVIDOR = os.environ.get("SELLER_SERVIDOR", "http://localhost:8000").rstrip("/")
TOKEN = os.environ.get("SELLER_TOKEN_AGENTE", "")
IMPRESSORA = os.environ.get("SELLER_IMPRESSORA", "")
INTERVALO = int(os.environ.get("SELLER_INTERVALO_IMPRESSAO", "5"))


def imprimir(caminho):
    cmd = ["lp"]
    if IMPRESSORA:
        cmd += ["-d", IMPRESSORA]
    if caminho.endswith(".zpl"):
        cmd += ["-o", "raw"]  # ZPL vai direto para a térmica, sem conversão
    else:
        cmd += ["-o", "fit-to-page"]
    subprocess.run(cmd + [caminho], check=True, capture_output=True, timeout=60)


def rodar():
    if not TOKEN:
        sys.exit("Defina SELLER_TOKEN_AGENTE.")
    cab = {"X-Token": TOKEN}
    print(f"Agente de impressão ligado. Servidor: {SERVIDOR}", flush=True)
    while True:
        try:
            pendentes = requests.get(f"{SERVIDOR}/api/etiquetas/pendentes", headers=cab, timeout=15).json()
            for p in pendentes:
                sn = p["order_sn"]
                ext = os.path.splitext(p["etiqueta"] or "")[1] or ".pdf"
                r = requests.get(f"{SERVIDOR}/api/etiquetas/{sn}/arquivo", headers=cab, timeout=60)
                r.raise_for_status()
                with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as f:
                    f.write(r.content)
                try:
                    imprimir(f.name)
                finally:
                    os.unlink(f.name)
                requests.post(f"{SERVIDOR}/api/etiquetas/{sn}/impresso", headers=cab, timeout=15)
                print(f"Impresso: {sn}", flush=True)
        except Exception as e:  # nunca para: tenta de novo no próximo ciclo
            print(f"Erro: {e}", flush=True)
        time.sleep(INTERVALO)


if __name__ == "__main__":
    rodar()
