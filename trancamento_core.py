"""Trancamento de UMA disciplina, com trava dura (espelha retirada_core).

ATENCAO — diferenca importante para a retirada: o fluxo de RETIRADA foi validado
numa tela real (EPR0064, 13/08/2026). O de TRANCAMENTO **nao** foi. Por isso este
modulo e AGRESSIVAMENTE fail-closed: em qualquer divergencia do DOM esperado ele
ABORTA e devolve um status, e nunca arrisca um clique irreversivel no escuro.

Alem disso, na UnB o trancamento de disciplina costuma abrir so no meio do
semestre. Fora do periodo a tela nem existe — devolvemos "indisponivel".

Status possiveis:
  trancada | nao_encontrada | trava_seguranca | indisponivel |
  sem_botao | sem_confirmar | incerta | erro
Somente "trancada" e sucesso; "incerta" = clique irreversivel pode ter saido
(o chamador alerta o usuario a conferir); os demais = nada irreversivel ocorreu.
"""

from __future__ import annotations

import bot

# Candidatos de acao do menu JSF (bean). Nao sabemos o exato da UnB, entao
# tentamos alguns; se nenhum levar a uma tela de trancamento reconhecivel,
# desistimos com seguranca ("indisponivel"). Nunca clicamos nada irreversivel
# so porque a acao "submeteu".
_ACOES_CANDIDATAS = [
    "menu_form_menu_discente_discente_menu:A]#{ trancamentoMatricula.iniciarTrancamento }",
    "menu_form_menu_discente_discente_menu:A]#{ trancamentoMatricula.popularSolicitacao }",
    "menu_form_menu_discente_discente_menu:A]#{ trancamentoDisciplina.iniciar }",
    "menu_form_menu_discente_discente_menu:A]#{ trancamentoUnidade.iniciarTrancamento }",
]


def _linhas_checkbox(page):
    """Todas as checkboxes da pagina + o texto da linha (tr) de cada uma."""
    return page.evaluate(
        """() => [...document.querySelectorAll("input[type=checkbox]")]
        .map(cb => {
            const tr = cb.closest('tr');
            return {name: cb.name || '', checked: cb.checked,
                    linha: tr ? tr.innerText.replace(/\\s+/g,' ').trim() : ''};
        }).filter(x => x.linha)""")


def _parece_tela_trancamento(page) -> bool:
    """So aceita como tela de trancamento se o texto fala em trancamento E ha
    ao menos uma checkbox numa linha com codigo de disciplina."""
    try:
        txt = (page.inner_text("body") or "").lower()
    except Exception:  # noqa: BLE001
        return False
    if "trancament" not in txt:
        return False
    import re
    for x in _linhas_checkbox(page):
        if re.search(r"[A-Z]{2,5}\d{3,5}", x["linha"]):
            return True
    return False


def abrir_trancamento(page) -> bool:
    """Tenta chegar numa tela de trancamento. Devolve True SO se reconhecer a
    tela; caso contrario False (sem efeito colateral irreversivel)."""
    if not bot.ir_para(page, bot.URL_PORTAL, tentativas=3):
        return False
    bot.aceitar_cookies(page)
    for acao in _ACOES_CANDIDATAS:
        try:
            if page.evaluate(bot.JS_MENU_JSCOOK, acao) == "submetido":
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=45000)
                except Exception:  # noqa: BLE001
                    pass
                page.wait_for_timeout(1200)
                if _parece_tela_trancamento(page):
                    return True
        except Exception:  # noqa: BLE001
            pass
        # volta ao portal antes do proximo candidato
        if not bot.ir_para(page, bot.URL_PORTAL, tentativas=2):
            return False
        bot.aceitar_cookies(page)
    return False


def trancar(page, codigo: str, turma: str, cred: dict, log=lambda *a: None) -> str:
    codigo = codigo.upper()
    if not abrir_trancamento(page):
        # tela nao encontrada — provavelmente fora do periodo de trancamento,
        # ou o bean do menu difere do esperado. Nada irreversivel ocorreu.
        log("aviso", f"não achei a tela de trancamento para {codigo} "
                     f"(período fechado ou fluxo não validado)")
        return "indisponivel"

    linhas = _linhas_checkbox(page)
    if not any(codigo in x["linha"].upper() for x in linhas):
        return "nao_encontrada"

    # marca SO a linha do alvo (turma como token isolado), desmarca o resto
    r = page.evaluate("""([cod, tur]) => {
        const norm = s => (s||'').toUpperCase().replace(/\\s+/g,' ');
        const re = tur ? new RegExp('(^|[^A-Z0-9])0*'+tur+'([^A-Z0-9]|$)') : null;
        for(const cb of document.querySelectorAll("input[type=checkbox]")){
            const tr = cb.closest('tr'); if(!tr) continue;
            const linha = norm(tr.innerText);
            const ehAlvo = linha.includes(cod) && (!re || re.test(linha));
            if(ehAlvo){ if(!cb.checked) cb.click(); }
            else if(cb.checked){ cb.click(); }
        }
        let n=0; for(const cb of document.querySelectorAll("input[type=checkbox]")) if(cb.checked) n++;
        return n;
    }""", [codigo, str(turma)])

    marcadas = [x for x in _linhas_checkbox(page) if x["checked"]]
    if r != 1 or len(marcadas) != 1 or codigo not in marcadas[0]["linha"].upper():
        log("erro", f"trava de segurança: {r} marcada(s), abortando trancamento")
        return "trava_seguranca"
    log("info", f"marcada só {codigo} T{turma} para trancamento")

    # ------------------------------------------------------------------
    # A partir daqui pode haver acao irreversivel. Nada pode LANCAR: sempre
    # devolvemos um status. O LIMIAR de irreversibilidade e marcado (clicou=True)
    # SO imediatamente antes do "Confirmar" final — o "Continuar" que o antecede
    # e reversivel (leva a uma tela de revisao), entao uma excecao antes do
    # confirm final e "erro" (sem risco), nao "incerta".
    # ------------------------------------------------------------------
    clicou = False
    try:
        # 1) Continuar / avancar para a tela de revisao (reversivel).
        # NAO incluir "Solicitar" aqui: em fluxos de etapa unica "Solicitar
        # Trancamento" E a propria submissao irreversivel (nao ha "Confirmar"
        # depois). Por isso "Solicitar" vai so na fase 3, sob o limiar clicou.
        avancou = False
        for sel in ("input[value*='Continuar' i]", "button:has-text('Continuar')",
                    "input[value*='Avançar' i]"):
            try:
                b = page.locator(sel).first
                if b.is_visible(timeout=1500):
                    b.click(timeout=45000)
                    avancou = True
                    break
            except Exception:  # noqa: BLE001
                continue
        if avancou:
            try:
                page.wait_for_load_state("domcontentloaded", timeout=45000)
            except Exception:  # noqa: BLE001
                pass
            page.wait_for_timeout(1500)

        # 2) senha, se a tela de confirmacao pedir
        try:
            campo = page.locator("input[type=password]").first
            if campo.is_visible(timeout=3000):
                campo.fill(cred.get("SIGAA_PASS", ""), timeout=8000)
        except Exception:  # noqa: BLE001
            pass

        # 3) Confirmar / Solicitar / Trancar (IRREVERSIVEL) — limiar marcado
        # ANTES do clique. "Solicitar" entra aqui (e nao na fase 1) porque num
        # fluxo de etapa unica ele e a submissao final.
        confirmou = False
        for sel in ("input[value*='Confirmar' i]", "button:has-text('Confirmar')",
                    "input[value*='Solicitar' i]", "button:has-text('Solicitar')",
                    "input[value*='Trancar' i]"):
            try:
                b = page.locator(sel).first
                if b.is_visible(timeout=1500):
                    clicou = True
                    b.click(timeout=45000)
                    confirmou = True
                    page.wait_for_timeout(2000)
                    break
            except Exception:  # noqa: BLE001
                continue
        if not confirmou:
            # chegamos a marcar, talvez avancar, mas nao houve botao de confirmar
            # -> nenhuma acao irreversivel foi disparada.
            return "sem_confirmar" if avancou else "sem_botao"
    except Exception as e:  # noqa: BLE001
        log("erro", f"exceção durante o trancamento ({type(e).__name__}) — "
                    f"estado {'INCERTO' if clicou else 'sem risco'} de {codigo}")
        return "incerta" if clicou else "erro"

    # confere relendo a tela (tambem protegido)
    try:
        if not abrir_trancamento(page):
            # nao consegui reabrir para conferir; se ja tinha clicado confirmar,
            # o estado e incerto.
            return "incerta" if clicou else "erro"
        ainda = [x for x in _linhas_checkbox(page)
                 if codigo in x["linha"].upper()
                 and "trancad" not in x["linha"].lower()]
    except Exception:  # noqa: BLE001
        return "incerta"
    if not ainda:
        log("ok", f"{codigo} trancada")
        return "trancada"
    return "ainda_presente"
