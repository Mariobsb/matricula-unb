"""Troca de turma: retira CIC0229 T01 e entra na T02 (Mandelli, manha).

ATENCAO: retirar matricula e DESTRUTIVO. A extraordinaria nao desfaz.
Por isso o script:

  1. confere na consulta PUBLICA se a turma de destino ainda tem vaga --
     se estiver lotada, ele ABORTA sem soltar nada;
  2. confere que voce esta mesmo matriculado na turma de origem;
  3. so age com --confirmo. Sem a flag, ele apenas mostra o que faria.

Depois da troca, tenta emendar ENE0068 T04 (SSTD), que so cabe na grade
depois que o horario de seg/qua 16h for liberado.

    python trocar.py              # mostra o plano, nao mexe em nada
    python trocar.py --confirmo   # executa
"""

from __future__ import annotations

import argparse
import sys

from playwright.sync_api import sync_playwright

import bot
from common import RAIZ, carregar_credenciais, log
from turmas import buscar

ORIGEM = {"codigo": "CIC0229", "turma": "01", "depto": "508"}
DESTINO = {"codigo": "CIC0229", "turma": "02", "depto": "508"}
BONUS = {"codigo": "ENE0068", "turma": "04", "depto": "443"}

ACAO_RETIRADA = ("menu_form_menu_discente_discente_menu:A]"
                 "#{ retiradaMatricula.popularSolicitacao }")


def vagas_publicas(alvo: dict) -> int | None:
    """Quantas vagas a turma tem agora, sem gastar a sessao autenticada."""
    for t in buscar(alvo["depto"]):
        if t["codigo"] == alvo["codigo"] and t["turma"].strip() == alvo["turma"]:
            return t["livres"]
    return None


def abrir_retirada(page) -> bool:
    page.goto(bot.URL_PORTAL, wait_until="domcontentloaded",
              timeout=bot.TIMEOUT_PADRAO)
    bot.aceitar_cookies(page)
    r = page.evaluate(bot.JS_MENU_JSCOOK, ACAO_RETIRADA)
    if r != "submetido":
        log(f"  menu de retirada nao respondeu ({r})", "erro")
        return False
    page.wait_for_load_state("domcontentloaded", timeout=bot.TIMEOUT_PADRAO)
    page.wait_for_timeout(1200)
    bot.capturar(page, "retirada-tela")
    return True


JS_MARCAR_RETIRADA = """
([codigo, turma]) => {
  const norm = s => (s || '').toUpperCase().replace(/\\s+/g, ' ').trim();
  const cod = norm(codigo), tur = norm(turma);
  for (const linha of document.querySelectorAll('tr')) {
    const txt = norm(linha.innerText);
    if (!txt.includes(cod)) continue;
    if (tur) {
      const re = new RegExp('(^|[^A-Z0-9])0*' + tur + '([^A-Z0-9]|$)');
      if (!re.test(txt)) continue;
    }
    const cb = linha.querySelector('input[type=checkbox]');
    if (!cb) return {ok:false, motivo:'sem_checkbox', txt: txt.slice(0,160)};
    if (cb.disabled) return {ok:false, motivo:'desabilitado', txt: txt.slice(0,160)};
    if (!cb.checked) cb.click();
    return {ok: cb.checked, motivo:'marcada', txt: txt.slice(0,160)};
  }
  return {ok:false, motivo:'linha_nao_encontrada'};
}
"""


def main() -> int:
    ap = argparse.ArgumentParser(description="Troca CIC0229 T01 -> T02")
    ap.add_argument("--confirmo", action="store_true",
                    help="executa de verdade (sem isso, so simula)")
    ap.add_argument("--sem-bonus", action="store_true",
                    help="nao tenta a ENE0068 T04 depois da troca")
    args = ap.parse_args()

    log("=" * 64, "forte")
    log("TROCA DE TURMA - CIC0229 T01 -> T02", "forte")
    log("=" * 64, "forte")

    log("Checando vaga no destino pela consulta publica...", "info")
    v = vagas_publicas(DESTINO)
    if v is None:
        log("Nao consegui ler as vagas da T02. ABORTANDO por seguranca.", "erro")
        return 1
    log(f"CIC0229 T02 tem {v} vaga(s) livre(s)", "ok" if v > 0 else "erro")
    if v <= 0:
        log("T02 LOTADA. Abortando - nao vou soltar a T01 sem destino.", "erro")
        return 1

    vb = vagas_publicas(BONUS) if not args.sem_bonus else None
    if vb is not None:
        log(f"ENE0068 T04 tem {vb} vaga(s) livre(s)", "ok" if vb > 0 else "aviso")

    if not args.confirmo:
        log("", "")
        log("SIMULACAO - nada foi alterado. O que eu faria:", "aviso")
        log("  1. retirar CIC0229 T01 (Koike, seg/qua 16:00-17:50)", "aviso")
        log(f"  2. matricular CIC0229 T02 (Mandelli, seg/qua 10:00-11:50, {v} vagas)",
            "aviso")
        if vb:
            log(f"  3. matricular ENE0068 T04 (SSTD, seg/qua 16:00-17:50, {vb} vagas)",
                "aviso")
        log("", "")
        log("Rode de novo com --confirmo para executar.", "aviso")
        return 0

    cred = carregar_credenciais()
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            user_data_dir=str(RAIZ / "perfil-navegador"), headless=False,
            viewport={"width": 1500, "height": 950},
            args=["--disable-blink-features=AutomationControlled"])
        ctx.set_default_timeout(bot.TIMEOUT_PADRAO)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            if not bot.fazer_login(page, cred):
                log("Nao autenticou. Abortando.", "erro")
                return 1

            if not abrir_retirada(page):
                return 1
            erro = bot.estado_pagina(page)
            if erro:
                log(f"Tela de retirada indisponivel: {erro}", "erro")
                return 1

            r = page.evaluate(JS_MARCAR_RETIRADA, [ORIGEM["codigo"], ORIGEM["turma"]])
            if not r.get("ok"):
                log(f"Nao consegui marcar a T01 para retirada: {r.get('motivo')}",
                    "erro")
                log("Assuma na janela do navegador.", "aviso")
                input()
                return 1
            log(f"  marcada para retirada: {r.get('txt','')[:90]}", "aviso")

            bot.clicar(page, r"Remover|Retirar|Confirmar", "confirmar retirada")
            page.wait_for_timeout(1500)
            bot.capturar(page, "retirada-apos")

            # a retirada tambem costuma pedir senha
            bot.preencher_confirmacao(page, cred)
            bot.capturar(page, "retirada-final")
            log("Retirada submetida. Entrando na T02 imediatamente.", "forte")

            alvos = [{"codigo": DESTINO["codigo"], "nome": "CIC0229 Mandelli",
                      "turmas": [DESTINO["turma"]]}]
            if not args.sem_bonus and (vb or 0) > 0:
                alvos.append({"codigo": BONUS["codigo"], "nome": "ENE0068 SSTD",
                              "turmas": [BONUS["turma"]]})

            for alvo in alvos:
                for tentativa in range(1, 9):
                    if not bot.abrir_tela_matricula(page):
                        log(f"  tela indisponivel, tentativa {tentativa}", "aviso")
                        page.wait_for_timeout(1200)
                        continue
                    bot.seguir_avisos_matricula(page)
                    res = bot.matricular_disciplina(page, alvo, cred, True)
                    log(f"  {alvo['codigo']}: {res}",
                        "ok" if res == "matriculada" else "erro")
                    if res in ("matriculada", "ja_matriculado"):
                        break
                    page.wait_for_timeout(1000)

            log("=" * 64, "forte")
            log("CONFIRA O RESULTADO NA JANELA E NO SEU HISTORICO.", "forte")
            log("=" * 64, "forte")
            input()
            return 0
        finally:
            try:
                ctx.close()
            except Exception:  # noqa: BLE001
                pass


if __name__ == "__main__":
    sys.exit(main())
