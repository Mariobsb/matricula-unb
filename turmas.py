"""Consulta a lista PUBLICA de turmas do SIGAA/UnB (nao exige login).

Serve para voce escolher os alvos com antecedencia e ter os codigos exatos na
mao antes das 10h. Escolher turma no calor do momento e o que mais custa tempo.

    python turmas.py --listar-deptos
    python turmas.py --depto 673
    python turmas.py --depto 673 --filtro "CIC00"
    python turmas.py --depto 673 --json alvos.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from common import UA, log

URL = "https://sigaa.unb.br/sigaa/public/turmas/listar.jsf"


def nova_sessao() -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "pt-BR,pt;q=0.9",
    })
    return s


def campos_do_form(html: str) -> tuple[dict, str]:
    """Extrai os campos do formTurma, incluindo o ViewState e o botao Buscar.

    Os ids `j_id_jsp_*` sao gerados pelo JSF e mudam entre versoes, entao sao
    lidos da pagina em vez de fixados no codigo.
    """
    sopa = BeautifulSoup(html, "lxml")
    form = sopa.find("form", id="formTurma") or sopa.find("form")
    if not form:
        raise RuntimeError("formTurma nao encontrado na pagina publica")
    dados, botao = {}, ""
    for el in form.find_all(["input", "select", "textarea"]):
        nome = el.get("name")
        if not nome:
            continue
        tipo = (el.get("type") or "").lower()
        if tipo == "submit":
            if (el.get("value") or "").strip().lower() == "buscar":
                botao = nome
            continue
        if el.name == "select":
            sel = el.find("option", selected=True) or el.find("option")
            dados[nome] = sel.get("value", "") if sel else ""
        else:
            dados[nome] = el.get("value", "")
    return dados, botao


def listar_deptos(html: str) -> list[tuple[str, str]]:
    sopa = BeautifulSoup(html, "lxml")
    sel = sopa.find("select", attrs={"name": re.compile("inputDepto")})
    if not sel:
        return []
    return [(o.get("value", ""), o.get_text(strip=True))
            for o in sel.find_all("option") if o.get("value", "0") != "0"]


def buscar(depto: str, nivel: str = "G", ano: int = 2026, periodo: int = 2,
           tentativas: int = 5) -> list[dict]:
    """Busca com retry: a consulta publica falha em silencio com alguma
    frequencia (devolve a home sem resultado em vez de erro HTTP)."""
    for n in range(1, tentativas + 1):
        try:
            r = _buscar_uma_vez(depto, nivel, ano, periodo)
            if r:
                return r
            log(f"  tentativa {n}/{tentativas}: resposta vazia, repetindo", "aviso")
        except Exception as e:  # noqa: BLE001
            log(f"  tentativa {n}/{tentativas}: {type(e).__name__}: {e}", "aviso")
        time.sleep(1.2 * n)
    return []


def _buscar_uma_vez(depto: str, nivel: str, ano: int, periodo: int) -> list[dict]:
    s = nova_sessao()
    # o JSF guarda a view na sessao: sem passar pela home antes, o POST cai
    # de volta na pagina publica sem resultado nenhum
    s.get("https://sigaa.unb.br/sigaa/public/home.jsf", timeout=40)
    r = s.get(URL, timeout=40)
    r.raise_for_status()
    dados, botao = campos_do_form(r.text)

    for chave, valor in (("inputNivel", nivel), ("inputDepto", depto),
                         ("inputAno", str(ano)), ("inputPeriodo", str(periodo))):
        for nome in list(dados):
            if nome.endswith(chave):
                dados[nome] = valor
    if botao:
        dados[botao] = "Buscar"

    # NAO enviar o header Origin: o SIGAA rejeita o POST e devolve a home
    # publica silenciosamente (proteccao anti-CSRF).
    r2 = s.post(URL, data=dados, timeout=60, headers={"Referer": URL})
    r2.raise_for_status()
    return parsear_turmas(r2.text)


def parsear_turmas(html: str) -> list[dict]:
    """Le a tabela de resultados.

    O SIGAA agrupa por disciplina: uma linha `agrupador` com "CIC0004 - NOME"
    e, abaixo dela, uma linha por turma. As colunas da turma sao:
    Codigo | Ano-Periodo | Docente | Horario | Vagas Ofertadas | Vagas Ocupadas | Local
    """
    sopa = BeautifulSoup(html, "lxml")
    tabela = sopa.find("table", class_="listagem") or sopa.find("table")
    if not tabela:
        return []

    turmas, cod_atual, nome_atual = [], "", ""
    for tr in tabela.find_all("tr"):
        classes = " ".join(tr.get("class") or [])
        texto = re.sub(r"\s+", " ", tr.get_text(" ", strip=True))

        if "agrupador" in classes or tr.find("span", class_="tituloDisciplina"):
            m = re.match(r"^([A-Z]{2,5}\d{3,5})\s*[-–]\s*(.*)$", texto)
            cod_atual, nome_atual = (m.group(1), m.group(2)) if m else ("", texto)
            continue
        if "linha" not in classes:
            continue

        cols = [re.sub(r"\s+", " ", td.get_text(" ", strip=True))
                for td in tr.find_all("td")]
        if len(cols) < 6:
            continue

        def num(s: str) -> int | None:
            s = (s or "").strip()
            return int(s) if s.isdigit() else None

        ofertadas, ocupadas = num(cols[-3]), num(cols[-2])
        livres = (ofertadas - ocupadas
                  if ofertadas is not None and ocupadas is not None else None)
        turmas.append({
            "codigo": cod_atual,
            "disciplina": nome_atual,
            "turma": cols[0].strip(),
            "docente": cols[2][:60] if len(cols) > 2 else "",
            "horario": cols[3][:80] if len(cols) > 3 else "",
            "ofertadas": ofertadas,
            "ocupadas": ocupadas,
            "livres": livres,
            "local": cols[-1][:30],
        })
    return turmas


def monitorar(depto: str, nivel: str, ano: int, periodo: int,
              filtro: str | None, intervalo: int) -> None:
    """Fica observando as vagas e avisa quando alguma turma abre.

    Util durante a janela da extraordinaria (07 a 14/08): gente desiste de
    disciplina o tempo todo, e a vaga volta para o balcao na hora.
    """
    log(f"Monitorando a cada {intervalo}s. Ctrl+C para parar.", "info")
    anterior: dict[str, int] = {}
    while True:
        turmas = buscar(depto, nivel, ano, periodo)
        if filtro:
            f = filtro.upper()
            turmas = [t for t in turmas
                      if f in t["codigo"].upper() or f in t["disciplina"].upper()]
        agora: dict[str, int] = {}
        for t in turmas:
            chave = f"{t['codigo']} T{t['turma']}"
            agora[chave] = t["livres"] if t["livres"] is not None else -1

        abriram = [k for k, v in agora.items()
                   if v > 0 and anterior.get(k, 0) <= 0 and anterior]
        for k in abriram:
            log(f"*** VAGA ABRIU: {k} -> {agora[k]} livre(s) ***", "ok")
            print("\a", end="", flush=True)   # bipe do terminal

        total = sum(1 for v in agora.values() if v > 0)
        log(f"{datetime.now():%H:%M:%S} - {len(agora)} turmas, "
            f"{total} com vaga livre" + (f" | ABRIRAM: {abriram}" if abriram else ""))
        anterior = agora
        time.sleep(intervalo)


def main() -> int:
    ap = argparse.ArgumentParser(description="Consulta publica de turmas SIGAA/UnB")
    ap.add_argument("--listar-deptos", action="store_true")
    ap.add_argument("--depto", help="id da unidade (veja --listar-deptos)")
    ap.add_argument("--nivel", default="G", help="G=graduacao (padrao)")
    ap.add_argument("--ano", type=int, default=2026)
    ap.add_argument("--periodo", type=int, default=2)
    ap.add_argument("--filtro", help="substring de codigo/nome para filtrar")
    ap.add_argument("--livres", action="store_true",
                    help="mostra apenas turmas com vaga livre")
    ap.add_argument("--json", help="salva o resultado neste arquivo")
    ap.add_argument("--monitor", type=int, metavar="SEG",
                    help="fica vigiando e avisa quando abrir vaga")
    args = ap.parse_args()

    if args.listar_deptos:
        s = nova_sessao()
        html = s.get(URL, timeout=40).text
        deps = listar_deptos(html)
        log(f"{len(deps)} unidades:", "info")
        for vid, nome in deps:
            print(f"  {vid:>6}  {nome}")
        return 0

    if not args.depto:
        ap.error("informe --depto ou --listar-deptos")

    if args.monitor:
        try:
            monitorar(args.depto, args.nivel, args.ano, args.periodo,
                      args.filtro, max(args.monitor, 30))
        except KeyboardInterrupt:
            log("monitor encerrado", "info")
        return 0

    log(f"Buscando turmas: depto={args.depto} nivel={args.nivel} "
        f"{args.ano}.{args.periodo}", "info")
    turmas = buscar(args.depto, args.nivel, args.ano, args.periodo)

    if args.filtro:
        f = args.filtro.upper()
        turmas = [t for t in turmas
                  if f in t["codigo"].upper() or f in t["disciplina"].upper()]
    if args.livres:
        turmas = [t for t in turmas if (t["livres"] or 0) > 0]

    log(f"{len(turmas)} turmas encontradas", "ok")
    print(f"  {'CODIGO':<9} {'T':<4} {'DISCIPLINA':<42} {'VAGAS':>10}  HORARIO")
    print("  " + "-" * 104)
    for t in turmas:
        livres = t["livres"]
        vagas = (f"{livres:>3} livre" + ("s" if livres != 1 else " ")
                 if livres is not None else "     ?    ")
        marca = "  " if (livres or 0) > 0 else "XX"
        print(f"{marca}{t['codigo']:<9} {t['turma']:<4} {t['disciplina'][:42]:<42} "
              f"{vagas:>10}  {t['horario'][:44]}")
    livres_tot = sum(1 for t in turmas if (t["livres"] or 0) > 0)
    log(f"{livres_tot} turma(s) com vaga livre agora", "ok" if livres_tot else "aviso")

    if args.json:
        Path(args.json).write_text(
            json.dumps(turmas, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"salvo em {args.json}", "ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
