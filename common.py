"""Utilitarios compartilhados: relogio do servidor, log e helpers de SIGAA/JSF."""

from __future__ import annotations

import email.utils
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests

RAIZ = Path(__file__).resolve().parent
LOGS = RAIZ / "logs"
LOGS.mkdir(exist_ok=True)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36")

BASE = "https://sigaa.unb.br"
URL_LOGIN_CAS = ("https://autenticacao.unb.br/sso-server/login"
                 "?service=https%3A%2F%2Fsig.unb.br%2Fsigaa%2Flogin%2Fcas")
URL_PORTAL = f"{BASE}/sigaa/portais/discente/discente.jsf"

_ARQ_LOG = LOGS / f"sessao-{datetime.now():%Y%m%d-%H%M%S}.log"


# ---------------------------------------------------------------- log

_CORES = {"ok": "\033[92m", "erro": "\033[91m", "aviso": "\033[93m",
          "info": "\033[96m", "forte": "\033[95m", "": ""}
_RESET = "\033[0m"


def log(msg: str, nivel: str = "") -> None:
    """Imprime com timestamp de milissegundos e grava no arquivo de log."""
    ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    linha = f"[{ts}] {msg}"
    cor = _CORES.get(nivel, "")
    print(f"{cor}{linha}{_RESET}" if cor else linha, flush=True)
    try:
        with open(_ARQ_LOG, "a", encoding="utf-8") as f:
            f.write(linha + "\n")
    except OSError:
        pass


def caminho_log() -> Path:
    return _ARQ_LOG


# ---------------------------------------------------------- relogio

def offset_servidor(url: str = BASE + "/sigaa/verTelaLogin.do",
                    amostras: int = 15, verboso: bool = True) -> float:
    """Estima quantos segundos o relogio do servidor esta a frente do local.

    O header HTTP `Date` tem resolucao de 1 segundo e e truncado para baixo,
    entao cada amostra subestima o offset real por uma fracao em [0, 1).
    O maximo das amostras e o estimador natural: converge para o offset
    verdadeiro conforme alguma amostra cai logo apos a virada do segundo.
    """
    s = requests.Session()
    s.headers["User-Agent"] = UA
    medidas = []
    for _ in range(amostras):
        try:
            t0 = time.time()
            r = s.head(url, timeout=8, allow_redirects=False)
            t1 = time.time()
        except Exception:  # noqa: BLE001
            time.sleep(0.2)
            continue
        cab = r.headers.get("Date")
        if not cab:
            continue
        try:
            srv = email.utils.parsedate_to_datetime(cab).timestamp()
        except (TypeError, ValueError):
            continue
        rtt = t1 - t0
        if rtt > 2.0:          # amostra ruidosa demais para ser util
            continue
        medidas.append(srv - (t0 + t1) / 2)
        time.sleep(0.12)

    if not medidas:
        if verboso:
            log("Nao consegui medir o relogio do servidor; usando relogio local.",
                "aviso")
        return 0.0

    off = max(medidas)
    if verboso:
        log(f"Relogio do servidor: {off:+.2f}s em relacao ao seu PC "
            f"({len(medidas)} amostras, dispersao "
            f"{max(medidas) - min(medidas):.2f}s)", "info")
        if abs(off) > 3:
            log("ATENCAO: seu relogio esta mais de 3s fora. O bot ja compensa, "
                "mas vale sincronizar o Windows (Configuracoes > Hora).", "aviso")
    return off


def agora_servidor(offset: float) -> datetime:
    return datetime.now() + timedelta(seconds=offset)


def dormir_ate(alvo: datetime, offset: float, rotulo: str = "alvo") -> None:
    """Bloqueia ate `alvo` no relogio do SERVIDOR, com contagem regressiva."""
    ultimo = None
    while True:
        restante = (alvo - agora_servidor(offset)).total_seconds()
        if restante <= 0:
            return
        # nos ultimos 10s, dorme em fatias curtas para acertar o instante
        if restante > 60:
            passo = 10
        elif restante > 10:
            passo = 1
        else:
            passo = 0.02
        inteiro = int(restante)
        if restante > 10 and inteiro != ultimo:
            ultimo = inteiro
            m, sg = divmod(inteiro, 60)
            h, m = divmod(m, 60)
            log(f"faltam {h:02d}:{m:02d}:{sg:02d} para {rotulo}")
        elif restante <= 10 and round(restante, 1) != ultimo:
            ultimo = round(restante, 1)
            log(f"T-{restante:5.2f}s", "forte")
        time.sleep(min(passo, max(restante, 0.001)))


# ------------------------------------------------------------ config

def carregar_config(caminho: Path | None = None) -> dict:
    caminho = caminho or (RAIZ / "config.json")
    if not caminho.exists():
        log(f"Config nao encontrada: {caminho}", "erro")
        log("Copie config.example.json para config.json e preencha.", "aviso")
        sys.exit(1)
    with open(caminho, encoding="utf-8") as f:
        cfg = json.load(f)
    return cfg


def carregar_credenciais() -> dict:
    """Le credenciais de .env (nunca versionado) ou variaveis de ambiente.

    O arquivo .env deve ser criado e preenchido pelo proprio usuario.
    """
    env = RAIZ / ".env"
    dados = {}
    if env.exists():
        for linha in env.read_text(encoding="utf-8").splitlines():
            linha = linha.strip()
            if not linha or linha.startswith("#") or "=" not in linha:
                continue
            k, v = linha.split("=", 1)
            dados[k.strip()] = v.strip().strip('"').strip("'")
    for chave in ("SIGAA_USER", "SIGAA_PASS", "SIGAA_CPF", "SIGAA_NASC"):
        if os.environ.get(chave):
            dados[chave] = os.environ[chave]
    return dados


# ------------------------------------------------- deteccao de erros

# Padroes que indicam que a pagina retornou erro em vez do conteudo esperado.
PADROES_ERRO = [
    (re.compile(r"sess[aã]o\s+expirou|sua\s+sess[aã]o", re.I), "sessao_expirada"),
    (re.compile(r"view\s+.{0,12}could\s+not\s+be\s+restored|viewexpired", re.I),
     "viewstate_expirado"),
    (re.compile(r"erro\s+ao\s+processar|ocorreu\s+um\s+erro|erro\s+inesperado", re.I),
     "erro_generico"),
    (re.compile(r"sistema\s+(em\s+manuten|indispon)", re.I), "manutencao"),
    (re.compile(r"servi[cç]o\s+temporariamente\s+indispon", re.I), "indisponivel"),
    (re.compile(r"503\s+service|502\s+bad\s+gateway|504\s+gateway", re.I), "gateway"),
    (re.compile(r"n[aã]o\s+(est[aá]|se\s+encontra)\s+no\s+per[ií]odo|"
                r"fora\s+do\s+per[ií]odo|per[ií]odo\s+de\s+matr[ií]cula\s+"
                r"(ainda\s+)?n[aã]o", re.I), "fora_do_periodo"),
    (re.compile(r"limite\s+de\s+usu[aá]rios|muitos\s+usu[aá]rios|"
                r"n[uú]mero\s+m[aá]ximo\s+de\s+sess", re.I), "lotado"),
]


def classificar_pagina(html: str, texto: str = "") -> str | None:
    """Devolve um rotulo de erro conhecido, ou None se a pagina parece ok."""
    alvo = (texto or "") + "\n" + (html or "")[:200_000]
    for padrao, rotulo in PADROES_ERRO:
        if padrao.search(alvo):
            return rotulo
    return None
