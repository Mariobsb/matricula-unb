"""Retirada de UMA disciplina, com trava dura (extraido do script validado 13/08).

So marca o checkbox da disciplina alvo; aborta se qualquer outra ficar marcada.
Usado pela troca. Reaproveita os helpers do motor bot.py.
"""

from __future__ import annotations

import re

import bot

ACAO_RETIRADA = ("menu_form_menu_discente_discente_menu:A]"
                 "#{ retiradaMatricula.popularSolicitacao }")


def _matriculas(page):
    return page.evaluate(
        """() => [...document.querySelectorAll("input[name='matriculas']")]
        .map(cb => ({checked: cb.checked,
                     linha: (cb.closest('tr')||{}).innerText.replace(/\\s+/g,' ').trim()}))""")


def codigos_matriculados(page) -> set[str]:
    out = set()
    for m in _matriculas(page):
        g = re.search(r"[A-Z]{2,5}\d{3,5}", m["linha"])
        if g:
            out.add(g.group())
    return out


def abrir_retirada(page) -> bool:
    bot.ir_para(page, bot.URL_PORTAL, tentativas=3)
    bot.aceitar_cookies(page)
    if page.evaluate(bot.JS_MENU_JSCOOK, ACAO_RETIRADA) != "submetido":
        return False
    try:
        page.wait_for_load_state("domcontentloaded", timeout=45000)
    except Exception:  # noqa: BLE001
        pass
    page.wait_for_timeout(1500)
    return True


def retirar(page, codigo: str, turma: str, cred: dict, log=lambda *a: None) -> str:
    """Retira SOMENTE `codigo` T`turma`. Devolve: retirada | nao_encontrada |
    trava_seguranca | erro. Confere antes e depois."""
    codigo = codigo.upper()
    if not abrir_retirada(page):
        return "tela_indisponivel"

    antes = codigos_matriculados(page)
    if codigo not in antes:
        return "nao_encontrada"

    # marca so a linha do alvo (turma como token isolado), desmarca o resto
    r = page.evaluate("""([cod, tur]) => {
        const norm = s => (s||'').toUpperCase().replace(/\\s+/g,' ');
        const re = tur ? new RegExp('(^|[^A-Z0-9])0*'+tur+'([^A-Z0-9]|$)') : null;
        for(const cb of document.querySelectorAll("input[name='matriculas']")){
            const linha = norm(cb.closest('tr') ? cb.closest('tr').innerText : '');
            const ehAlvo = linha.includes(cod) && (!re || re.test(linha));
            if(ehAlvo){ if(!cb.checked) cb.click(); }
            else if(cb.checked){ cb.click(); }
        }
        let n=0; for(const cb of document.querySelectorAll("input[name='matriculas']")) if(cb.checked) n++;
        return n;
    }""", [codigo, str(turma)])

    marcadas = [m for m in _matriculas(page) if m["checked"]]
    if r != 1 or len(marcadas) != 1 or codigo not in marcadas[0]["linha"].upper():
        log("erro", f"trava de segurança: {r} marcada(s), abortando retirada")
        return "trava_seguranca"
    log("info", f"marcada só {codigo} T{turma} para retirada")

    # A PARTIR DAQUI a acao pode ser irreversivel. Nada pode LANCAR excecao —
    # se lancasse, o chamador (troca) nao saberia se a retirada saiu, e pularia
    # o rollback. Entao envolvemos tudo e devolvemos SEMPRE um status; se algo
    # der errado apos o clique, devolvemos "incerta" (o chamador NAO reinscreve
    # as cegas; alerta o usuario para conferir).
    clicou = False
    try:
        # LIMIAR de irreversibilidade: marca ANTES do evaluate. Se o clique
        # disparar navegacao e o proprio evaluate lancar ("context destroyed"),
        # o clique pode ter saido — trata como INCERTA, nunca "sem risco".
        clicou = True
        if not page.evaluate("""() => { const b=document.querySelector(
                "input[id$=':cmdButtonRetirarDisciplina']"); if(!b) return false;
                b.click(); return true; }"""):
            clicou = False   # botao nem existia -> nada aconteceu
            return "erro"
        try:
            page.wait_for_load_state("domcontentloaded", timeout=45000)
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_timeout(2000)
        bot.aceitar_cookies(page)   # o banner reaparece na tela de solicitacao

        try:
            campo = page.locator("input[type=password]").first
            if campo.is_visible(timeout=3000):
                campo.fill(cred.get("SIGAA_PASS", ""), timeout=8000)
        except Exception:  # noqa: BLE001
            pass
        for sel in ("input[value*='Confirmar' i]", "input[value*='Retirar' i]"):
            try:
                b = page.locator(sel).first
                if b.is_visible(timeout=1500):
                    b.click(timeout=45000)
                    page.wait_for_timeout(2000)
                    break
            except Exception:  # noqa: BLE001
                continue
    except Exception as e:  # noqa: BLE001
        log("erro", f"exceção durante a retirada ({type(e).__name__}) — "
                    f"estado INCERTO de {codigo}")
        return "incerta" if clicou else "erro"

    # REGRA DO SIGAA: so 1 retirada por matricula+turma pelo Portal do Discente.
    # Se a disciplina JA foi retirada uma vez neste periodo (e depois rematriculada),
    # o SIGAA recusa a segunda com essa mensagem — o clique sai, mas nada muda.
    try:
        corpo = (page.inner_text("body") or "").lower()
    except Exception:  # noqa: BLE001
        corpo = ""
    if "apenas uma retirada" in corpo or "permitido apenas uma" in corpo:
        log("aviso", f"{codigo}: SIGAA só permite UMA retirada da mesma turma pelo "
                     f"portal — já foi retirada antes; não dá para retirar de novo")
        return "ja_retirada_antes"

    # confere lendo a lista de novo (tambem protegido)
    try:
        if not abrir_retirada(page):
            return "incerta"
        depois = codigos_matriculados(page)
    except Exception:  # noqa: BLE001
        return "incerta"
    if codigo not in depois:
        log("ok", f"{codigo} retirada; restam {len(depois)}")
        return "retirada"
    return "ainda_presente"
