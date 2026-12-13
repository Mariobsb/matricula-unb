"""Caçador de vagas: vigia desistências e matricula sozinho quando abrir.

Como funciona, e por que assim:

  - Vigia pela consulta PUBLICA, que nao exige login. Enquanto nao ha vaga,
    nenhuma sessao autenticada e aberta - nao ha o que expirar nem o que
    disputar com voce se estiver usando o SIGAA no navegador.
  - So quando aparece vaga em um alvo ele loga, matricula e sai. O login
    custa ~10s com o servidor saudavel, e a vaga costuma durar mais que isso.
  - Recusa alvo que choca com a grade que voce ja fechou, para nao gastar
    tentativa em algo que o SIGAA rejeitaria.

    python cacador.py --simular     # so vigia e avisa, NAO matricula
    python cacador.py               # vigia e matricula quando abrir
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright
from turmas import _buscar_uma_vez

import bot
from common import RAIZ, carregar_credenciais, log

CONFIG = RAIZ / "cacador.json"
FIM_DA_JANELA = datetime(2026, 8, 14, 23, 59, 0)


# ----------------------------------------------------- choque de horario

def blocos(codigo: str) -> set[tuple[str, str, str]]:
    saida = set()
    for parte in (codigo or "").split():
        m = re.fullmatch(r"([2-7]+)([MTN])([1-6]+)", parte.strip())
        if m:
            dias, turno, slots = m.groups()
            saida |= {(d, turno, s) for d in dias for s in slots}
    return saida


def checar_choque(horario: str, grade: dict, proibidos: list) -> str | None:
    b = blocos(horario)
    for nome, h in grade.items():
        if b & blocos(h):
            return f"choca com {nome}"
    for regra in proibidos:
        dias, turno = regra["dias"], regra["turno"]
        if any(d in dias and t == turno for d, t, _ in b):
            return f"horario proibido ({regra.get('rotulo', regra['dias'])})"
    return None


# ------------------------------------------------------------ matricula

def matricular(alvos_com_vaga: list[dict], cred: dict) -> dict[str, str]:
    """Abre o navegador SO agora, matricula o que abriu, e fecha."""
    resultados: dict[str, str] = {}
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            user_data_dir=str(RAIZ / "perfil-cacador"), headless=False,
            viewport={"width": 1400, "height": 900},
            args=["--disable-blink-features=AutomationControlled"])
        ctx.set_default_timeout(bot.TIMEOUT_PADRAO)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        # sem isto o confirm() do botao cancela todo submit (ver README)
        def _dialogo(d):
            log(f"    dialogo: '{d.message[:60]}' -> aceitando", "ok")
            try:
                d.accept()
            except Exception:  # noqa: BLE001
                pass

        page.on("dialog", _dialogo)
        ctx.on("page", lambda p: p.on("dialog", _dialogo))

        try:
            if not bot.fazer_login(page, cred):
                return {a["codigo"]: "falha_login" for a in alvos_com_vaga}
            for alvo in alvos_com_vaga:
                rot = f"{alvo['codigo']} T{alvo['turma']}"
                log(f"  >>> tentando {rot}", "forte")
                for t in range(1, 7):
                    if not bot.abrir_tela_matricula(page):
                        time.sleep(2)
                        continue
                    bot.seguir_avisos_matricula(page)
                    r = bot.matricular_disciplina(
                        page, {"codigo": alvo["codigo"], "nome": alvo["codigo"],
                               "turmas": [alvo["turma"]]}, cred, True)
                    resultados[rot] = r
                    if r in ("matriculada", "ja_matriculado"):
                        log(f"  *** {rot}: {r} ***", "ok")
                        print("\a", end="", flush=True)
                        break
                    log(f"    {rot}: {r} (tentativa {t}/6)", "aviso")
                    time.sleep(2)
                resultados.setdefault(rot, "nao_conseguiu")
        finally:
            try:
                ctx.close()
            except Exception:  # noqa: BLE001
                pass
    return resultados


# ----------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description="Caçador de vagas SIGAA/UnB")
    ap.add_argument("--simular", action="store_true",
                    help="so avisa quando abrir vaga; nao matricula")
    ap.add_argument("--seg", type=int, help="intervalo entre rodadas")
    args = ap.parse_args()

    if not CONFIG.exists():
        log(f"crie {CONFIG.name} primeiro (veja cacador.example.json)", "erro")
        return 1
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    grade = cfg.get("grade_atual", {})
    proibidos = cfg.get("horarios_proibidos", [])
    intervalo = args.seg or int(cfg.get("intervalo_s", 180))
    alvos = [a for a in cfg["alvos"] if a.get("ativo", True)]
    # os alvos (codigo + turma) valem para UM semestre: sem "periodo" no
    # cacador.json, continua no semestre em que foram escritos (2026.2)
    from turmas import ler_periodo
    periodo = ler_periodo(cfg.get("periodo")) or (2026, 2)
    log(f"Período das turmas: {periodo[0]}.{periodo[1]} (campo \"periodo\" do cacador.json)", "info")
    cred = carregar_credenciais()

    log("=" * 66, "forte")
    log("CACADOR DE VAGAS" + ("  [SIMULACAO]" if args.simular else ""), "forte")
    log(f"{len(alvos)} alvo(s), rodada a cada {intervalo}s, ate "
        f"{FIM_DA_JANELA:%d/%m %H:%M}", "info")
    for a in alvos:
        log(f"   - {a['codigo']} T{a['turma']} {a.get('nome', '')}")
    log("=" * 66, "forte")

    conquistados: set[str] = set()
    anterior: dict[str, int] = {}
    rodada = 0

    while datetime.now() < FIM_DA_JANELA:
        rodada += 1
        pendentes = [a for a in alvos
                     if f"{a['codigo']} T{a['turma']}" not in conquistados]
        if not pendentes:
            log("Todos os alvos conquistados. Encerrando.", "ok")
            return 0

        # uma leitura por unidade, nao uma por alvo
        por_depto: dict[str, list[dict]] = {}
        for a in pendentes:
            por_depto.setdefault(a["depto"], []).append(a)

        abriram, estado = [], {}
        for dep, lista in por_depto.items():
            try:
                linhas = _buscar_uma_vez(dep, "G", *periodo)
            except Exception:  # noqa: BLE001
                continue
            for r in linhas:
                for a in lista:
                    if r["codigo"] == a["codigo"] and \
                            r["turma"].strip() == a["turma"]:
                        rot = f"{a['codigo']} T{a['turma']}"
                        livres = r["livres"] or 0
                        estado[rot] = livres
                        c = checar_choque(r["horario"], grade, proibidos)
                        if livres > 0 and not c:
                            abriram.append({**a, "livres": livres,
                                            "horario": r["horario"]})
                        elif livres > 0 and c:
                            log(f"  {rot} tem {livres} vaga(s) mas {c}", "aviso")

        if estado:
            mudou = [f"{k}:{anterior[k]}->{v}" for k, v in estado.items()
                     if k in anterior and anterior[k] != v]
            log(f"[{rodada:04d}] " + "  ".join(f"{k}={v}" for k, v in estado.items())
                + ("   *** " + " | ".join(mudou) if mudou else ""))
            anterior = estado
        else:
            log(f"[{rodada:04d}] SIGAA sem resposta")

        if abriram:
            for a in abriram:
                log(f"*** VAGA ABRIU: {a['codigo']} T{a['turma']} "
                    f"({a['livres']} livre(s)) ***", "ok")
                print("\a", end="", flush=True)
            if args.simular:
                log("SIMULACAO: nao vou matricular. Aja voce.", "aviso")
            else:
                res = matricular(abriram, cred)
                for rot, r in res.items():
                    log(f"  resultado {rot}: {r}",
                        "ok" if r in ("matriculada", "ja_matriculado") else "erro")
                    if r in ("matriculada", "ja_matriculado"):
                        conquistados.add(rot)

        time.sleep(intervalo)

    log("Janela da extraordinaria encerrada.", "aviso")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        log("cacador encerrado", "info")
