"""Bot de matricula extraordinaria - SIGAA/UnB.

Estrategia (a vantagem vem de preparo e precisao, nao de volume de requisicoes):

  1. Loga MUITO antes das 10h, quando o CAS ainda esta vazio. Essa e a maior
     vantagem isolada: as 10h o gargalo e o login, nao a matricula.
  2. Mantem a sessao viva com pings leves ate o disparo.
  3. Sincroniza com o relogio do SERVIDOR (o do PC costuma estar segundos fora).
  4. Dispara um pouco antes das 10h e faz polling curto na virada, porque o
     servidor pode liberar alguns instantes depois do horario nominal.
  5. Faz retry com backoff em erro/lentidao, sempre em UMA sessao e UMA
     requisicao por vez.

O navegador abre visivel de proposito: se o bot se perder, voce assume o
controle na mesma janela, com a sessao ja logada e quente.

Uso:
    python bot.py --ensaio     # ensaio: navega e mapeia, NAO confirma nada
    python bot.py              # producao: espera as 10h e executa
    python bot.py --agora      # executa imediatamente (sem esperar o horario)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path

from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

from common import (BASE, LOGS, RAIZ, URL_LOGIN_CAS, URL_PORTAL, agora_servidor,
                    carregar_config, carregar_credenciais, classificar_pagina,
                    dormir_ate, log, offset_servidor)

PERFIL = RAIZ / "perfil-navegador"   # sessao persistente entre execucoes
TIMEOUT_PADRAO = 45_000              # ms; servidor sob carga demora


# ----------------------------------------------------- captura/auditoria

_seq = 0


def capturar(page, rotulo: str, tirar_foto: bool = True) -> Path:
    """Salva HTML (e screenshot) do estado atual para auditoria posterior."""
    global _seq
    _seq += 1
    base = LOGS / f"{_seq:03d}-{rotulo}"
    try:
        base.with_suffix(".html").write_text(page.content(), encoding="utf-8")
        if tirar_foto:
            page.screenshot(path=str(base.with_suffix(".png")), full_page=True)
    except Exception as e:  # noqa: BLE001
        log(f"  (falha ao capturar {rotulo}: {type(e).__name__})", "aviso")
    return base


def texto_pagina(page) -> str:
    try:
        return page.inner_text("body", timeout=5000)
    except Exception:  # noqa: BLE001
        return ""


def estado_pagina(page) -> str | None:
    """Classifica a pagina atual como erro conhecido, ou None se parece ok."""
    try:
        url = page.url
        # o SIGAA nao mostra stack trace: ele redireciona, e a URL denuncia
        if "expirada.jsp" in url:
            return "sessao_expirada"
        if "questionarios.jsf" in url:
            return "questionario_pendente"
        if "sigaa_manutencao" in url:
            return "manutencao"
        return classificar_pagina(page.content(), texto_pagina(page))
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------- clique resiliente em JSF

# Elementos que podem carregar o texto que procuramos. Precisa ser generoso:
# o SIGAA poe item de menu em <td onclick>, botao em <input type=submit> e
# titulo de tela em <h2>. Faltar um tipo aqui faz o bot "nao achar" o alvo.
SELETOR = ("a, td, th, span, div, li, p, label, legend, caption, "
           "h1, h2, h3, h4, h5, h6, button, "
           "input[type=submit], input[type=button]")

JS_ACHAR = """
(padrao) => {
  const re = new RegExp(padrao, 'i');
  const sel = __SEL__;
  const achados = [];
  for (const el of document.querySelectorAll(sel)) {
    const txt = (el.innerText || el.textContent || el.value || '').trim();
    if (!txt || txt.length > 140 || !re.test(txt)) continue;
    // prefere o elemento mais profundo: descarta se algum filho tambem casa
    let filhoCasa = false;
    for (const f of el.querySelectorAll(sel)) {
      const ft = (f.innerText || f.textContent || f.value || '').trim();
      if (ft && ft.length <= 140 && re.test(ft)) { filhoCasa = true; break; }
    }
    if (filhoCasa) continue;
    const r = el.getBoundingClientRect();
    achados.push({
      tag: el.tagName, texto: txt.slice(0, 90),
      temOnclick: !!el.getAttribute('onclick'),
      href: (el.getAttribute('href') || '').slice(0, 120),
      visivel: r.width > 0 && r.height > 0,
    });
  }
  return achados;
}
"""

JS_CLICAR = """
(padrao) => {
  const re = new RegExp(padrao, 'i');
  const sel = __SEL__;
  let alvo = null;
  for (const el of document.querySelectorAll(sel)) {
    const txt = (el.innerText || el.textContent || el.value || '').trim();
    if (!txt || txt.length > 140 || !re.test(txt)) continue;
    let filhoCasa = false;
    for (const f of el.querySelectorAll(sel)) {
      const ft = (f.innerText || f.textContent || f.value || '').trim();
      if (ft && ft.length <= 140 && re.test(ft)) { filhoCasa = true; break; }
    }
    if (filhoCasa) continue;
    const r = el.getBoundingClientRect();
    const visivel = r.width > 0 && r.height > 0;
    // um item visivel sempre ganha de um escondido
    if (!alvo || (visivel && !alvo.visivel)) alvo = {el, visivel};
    if (visivel) break;
  }
  if (!alvo) return 'nao_encontrado';
  const el = alvo.el;
  // menus do SIGAA vivem em <td onclick="...jsfcljs(...)">, escondidos ate o
  // hover. Disparar o onclick direto e mais confiavel que simular o hover.
  const oc = el.getAttribute('onclick');
  if (oc) { try { new Function(oc).call(el); return 'onclick'; } catch (e) {} }
  const href = el.getAttribute('href') || '';
  if (href.startsWith('javascript:')) {
    try { new Function(href.slice(11)).call(el); return 'href_js'; } catch (e) {}
  }
  el.click();
  return 'click';
}
"""

JS_ACHAR = JS_ACHAR.replace("__SEL__", repr(SELETOR))
JS_CLICAR = JS_CLICAR.replace("__SEL__", repr(SELETOR))


def clicar(page, padrao: str, descricao: str = "", timeout: int = TIMEOUT_PADRAO) -> bool:
    """Clica no item cujo texto casa com `padrao` (regex), mesmo se escondido."""
    desc = descricao or padrao
    try:
        achados = page.evaluate(JS_ACHAR, padrao)
    except Exception:  # noqa: BLE001
        achados = []
    if not achados:
        log(f"  nao achei '{desc}' na pagina", "aviso")
        return False
    if len(achados) > 1:
        log(f"  {len(achados)} candidatos para '{desc}': "
            f"{[a['texto'][:40] for a in achados[:4]]}")

    url_antes = page.url
    try:
        with page.expect_navigation(timeout=timeout, wait_until="domcontentloaded"):
            modo = page.evaluate(JS_CLICAR, padrao)
        log(f"  cliquei '{desc}' (via {modo})", "ok")
        return True
    except PWTimeout:
        # nem todo clique navega: pode ser AJAX ou abertura de submenu
        if page.url != url_antes:
            log(f"  cliquei '{desc}' (url mudou)", "ok")
            return True
        log(f"  clique em '{desc}' nao navegou (pode ser submenu/AJAX)", "aviso")
        return True
    except Exception as e:  # noqa: BLE001
        log(f"  erro ao clicar '{desc}': {type(e).__name__}: {e}", "erro")
        return False


# -------------------------------------------------------------- login

def esta_logado(page) -> bool:
    try:
        txt = texto_pagina(page).lower()
    except Exception:  # noqa: BLE001
        return False
    if "autenticação integrada" in txt and "digite seu login" in txt:
        return False
    marcas = ("portal do discente", "menu discente", "sair do sistema",
              "módulos", "modulos", "caixa postal")
    return any(m in txt for m in marcas)


def ir_para(page, url: str, tentativas: int = 8) -> bool:
    """Navega com retry. Sob carga o SIGAA recusa conexao e o goto levanta
    excecao: sem isso o bot morre em vez de insistir."""
    for i in range(1, tentativas + 1):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=TIMEOUT_PADRAO)
            return True
        except Exception as e:  # noqa: BLE001
            log(f"  navegacao falhou ({type(e).__name__}) {i}/{tentativas}",
                "aviso")
            try:
                page.wait_for_timeout(2500)
            except Exception:  # noqa: BLE001
                return False
    return False


def fazer_login(page, cred: dict) -> bool:
    """Login via CAS. A senha vem do .env que VOCE preencheu; nunca fica no codigo."""
    log("Abrindo o portal...", "info")
    if not ir_para(page, URL_PORTAL):
        log("Servidor nao respondeu ao abrir o portal.", "erro")
        return False
    aceitar_cookies(page)

    if esta_logado(page):
        log("Sessao anterior ainda valida - login nao foi necessario.", "ok")
        return True

    if "autenticacao.unb.br" not in page.url:
        if not ir_para(page, URL_LOGIN_CAS):
            return False

    usuario, senha = cred.get("SIGAA_USER"), cred.get("SIGAA_PASS")
    if not usuario or not senha:
        log("Sem credenciais no .env - faca o login na janela do navegador.", "aviso")
        return aguardar_login_manual(page)

    log(f"Autenticando como {usuario}...", "info")
    try:
        page.fill("#username", usuario, timeout=15_000)
        page.fill("#password", senha, timeout=15_000)
        with page.expect_navigation(timeout=TIMEOUT_PADRAO,
                                    wait_until="domcontentloaded"):
            page.click("#login-form button, #login-form input[type=submit]")
    except Exception as e:  # noqa: BLE001
        log(f"Falha ao submeter o login: {type(e).__name__}: {e}", "erro")
        return aguardar_login_manual(page)

    resolver_intersticiais(page)

    if esta_logado(page):
        log("Login OK.", "ok")
        capturar(page, "login-ok")
        return True

    txt = texto_pagina(page).lower()
    if "senha" in txt and ("inválid" in txt or "incorret" in txt or "falhou" in txt):
        log("Usuario ou senha rejeitados pelo CAS. Confira o .env.", "erro")
    capturar(page, "login-falhou")
    return aguardar_login_manual(page)


def aguardar_login_manual(page, limite_s: int = 600) -> bool:
    """Fallback: voce loga na janela aberta e o bot segue quando detectar."""
    log("=" * 62, "aviso")
    log("FACA O LOGIN NA JANELA DO NAVEGADOR QUE ESTA ABERTA.", "aviso")
    log("O bot continua sozinho assim que detectar a sessao.", "aviso")
    log("=" * 62, "aviso")
    fim = time.time() + limite_s
    while time.time() < fim:
        resolver_intersticiais(page)
        if esta_logado(page):
            log("Sessao detectada. Seguindo.", "ok")
            return True
        time.sleep(2)
    log("Tempo esgotado esperando o login manual.", "erro")
    return False


def aceitar_cookies(page) -> None:
    """Fecha o banner de cookies (botao 'Ciente') se estiver na frente."""
    for sel in ("text=Ciente", "#sigaa-cookie-consent button",
                "button:has-text('Ciente')"):
        try:
            el = page.locator(sel).first
            if el.is_visible(timeout=1200):
                el.click(timeout=3000)
                log("  banner de cookies fechado")
                return
        except Exception:  # noqa: BLE001
            continue


def resolver_intersticiais(page) -> None:
    """Passa por telas intermediarias: cookies, escolha de vinculo, avisos."""
    aceitar_cookies(page)
    txt = texto_pagina(page).lower()

    # tela de escolha de vinculo (aluno com mais de um curso/matricula)
    if "vínculo" in txt or "vinculo" in txt:
        if "escolha" in txt or "selecione" in txt or "meus vínculos" in txt:
            log("  tela de vinculos detectada; escolhendo o vinculo ativo", "aviso")
            capturar(page, "vinculos")
            for padrao in (r"ativo", r"graduação|graduacao"):
                if clicar(page, padrao, "vinculo ativo", timeout=20_000):
                    page.wait_for_timeout(1200)
                    break

    # avisos/termos com botao de continuar
    for padrao in (r"^continuar$", r"^ok$", r"^entrar$"):
        try:
            el = page.locator(f"text=/{padrao}/i").first
            if el.is_visible(timeout=800):
                el.click(timeout=5000)
                page.wait_for_timeout(800)
        except Exception:  # noqa: BLE001
            pass


def verificar_bloqueios(page) -> bool:
    """Checagem pre-voo: coisas que travam a matricula e so voce pode resolver.

    A principal e o questionario de avaliacao institucional pendente: ele
    intercepta a navegacao e some com qualquer outra tela ate ser respondido.
    Descobrir isso as 10h00 custa a vaga.
    """
    if not ir_para(page, URL_PORTAL, tentativas=3):
        log("Nao consegui abrir o portal para a checagem; seguindo.", "aviso")
        return True

    if "questionarios.jsf" in page.url:
        capturar(page, "bloqueio-questionario")
        log("=" * 62, "erro")
        log("QUESTIONARIO DE AVALIACAO PENDENTE.", "erro")
        log("O SIGAA vai te jogar nessa tela em vez da matricula.", "erro")
        log("Responda AGORA na janela do navegador, antes das 10h.", "erro")
        log("=" * 62, "erro")
        return False

    txt = texto_pagina(page).lower()
    if "avaliação institucional" in txt and "pendente" in txt:
        log("Ha aviso de avaliacao institucional pendente no portal. "
            "Confira se ela bloqueia a matricula.", "aviso")
    log("Checagem pre-voo: nenhum bloqueio obvio.", "ok")
    return True


def manter_viva(page, ate: datetime, offset: float, intervalo_s: int = 150) -> None:
    """Pings leves para a sessao nao expirar antes do disparo."""
    log(f"Mantendo a sessao viva ate {ate:%H:%M:%S} (ping a cada {intervalo_s}s)",
        "info")
    while agora_servidor(offset) < ate:
        dormir_ate(min(ate, agora_servidor(offset) + timedelta(seconds=intervalo_s)),
                   offset, "proximo ping")
        if agora_servidor(offset) >= ate:
            break
        try:
            page.goto(URL_PORTAL, wait_until="domcontentloaded", timeout=30_000)
            ok = esta_logado(page)
            log(f"  ping: {'sessao viva' if ok else 'SESSAO CAIU'}",
                "ok" if ok else "erro")
            if not ok:
                log("  tentando relogar...", "aviso")
                fazer_login(page, carregar_credenciais())
        except Exception as e:  # noqa: BLE001
            log(f"  ping falhou ({type(e).__name__}) - servidor lento, seguindo",
                "aviso")


# --------------------------------------------- fluxo de matricula

PADRAO_MENU_ENSINO = r"^\s*Ensino\s*$"
PADRAO_MATRICULA_ONLINE = r"Matr[ií]cula\s+On-?\s?Line"
PADRAO_EXTRAORDINARIA = r"Realizar\s+Matr[ií]cula\s+Extraordin[aá]ria"

URL_EXTRAORDINARIA = (f"{BASE}/sigaa/graduacao/matricula/extraordinaria/"
                      "matricula_extraordinaria.jsf")

# O menu do SIGAA e JSCookMenu: os itens nao sao links, sao valores que vao no
# hidden `jscook_action` do form do menu, que entao e submetido. Esta string e
# especifica da UnB (outras universidades usam prefixos diferentes).
ACAO_MENU_EXTRAORDINARIA = (
    "menu_form_menu_discente_discente_menu:A]#{ matriculaExtraordinaria.iniciar}")

JS_MENU_JSCOOK = """
(acao) => {
  const f = document.getElementById('menu:form_menu_discente')
        || document.forms['menu:form_menu_discente'];
  if (!f) return 'sem_form';
  const campo = f.querySelector("input[name='jscook_action']");
  if (!campo) return 'sem_campo';
  campo.value = acao;
  f.submit();
  return 'submetido';
}
"""


def abrir_tela_matricula(page) -> bool:
    """Chega na tela da extraordinaria por tres caminhos, do mais direto ao mais frágil.

    1) URL direta -- nao depende de menu nenhum, e o caminho mais rapido.
    2) jscook_action -- submete o form do menu com a acao da UnB.
    3) percorrer o menu clicando nos textos -- ultimo recurso.
    """
    # Caminho principal: portal -> menu. Ir direto na URL da tela faz o SIGAA
    # acusar "voce utilizou o botao voltar do navegador" e devolver o portal.
    try:
        if ir_para(page, URL_PORTAL, tentativas=3):
            aceitar_cookies(page)
            r = page.evaluate(JS_MENU_JSCOOK, ACAO_MENU_EXTRAORDINARIA)
            if r == "submetido":
                page.wait_for_load_state("domcontentloaded",
                                         timeout=TIMEOUT_PADRAO)
                page.wait_for_timeout(900)
                if tela_de_matricula(page):
                    log("  entrei pelo menu (jscook_action)", "ok")
                    return True
            log(f"  menu nao resolveu ({r})", "aviso")
    except Exception as e:  # noqa: BLE001
        log(f"  menu falhou: {type(e).__name__}", "aviso")

    try:
        page.goto(URL_EXTRAORDINARIA, wait_until="domcontentloaded",
                  timeout=TIMEOUT_PADRAO)
        aceitar_cookies(page)
        if tela_de_matricula(page):
            log("  entrei pela URL direta", "ok")
            return True
        log(f"  URL direta nao abriu a tela (url={page.url[:70]})", "aviso")
    except Exception as e:  # noqa: BLE001
        log(f"  URL direta falhou: {type(e).__name__}", "aviso")

    log("  ultimo recurso: percorrendo o menu Ensino", "aviso")
    clicar(page, PADRAO_MENU_ENSINO, "menu Ensino", timeout=8000)
    page.wait_for_timeout(400)
    clicar(page, PADRAO_MATRICULA_ONLINE, "Matricula On-Line", timeout=8000)
    page.wait_for_timeout(400)
    clicar(page, PADRAO_EXTRAORDINARIA, "Realizar Matricula Extraordinaria")
    return tela_de_matricula(page)


def tela_de_matricula(page) -> bool:
    """Confirma que estamos na tela da extraordinaria.

    Exige o campo de busca por codigo existir de fato. Checar so a URL dava
    falso positivo: o SIGAA devolve o portal (mantendo a URL por um instante)
    quando rejeita a navegacao, e o bot seguia buscando numa tela sem formulario.
    """
    try:
        if "expirada.jsp" in page.url or "questionarios.jsf" in page.url:
            return False
        return bool(page.evaluate(
            """() => !!(document.getElementById('form:txtCodigo')
                       || document.querySelector("input[id$=':txtCodigo']"))"""))
    except Exception:  # noqa: BLE001
        return False


def seguir_avisos_matricula(page) -> None:
    """A tela inicial de matricula tem um aviso com botao 'Iniciar Seleção'."""
    for padrao, desc in (
        (r"Iniciar\s+Sele[cç][aã]o", "Iniciar Selecao"),
        (r"^\s*Continuar\s*>?>?\s*$", "Continuar"),
    ):
        achados = page.evaluate(JS_ACHAR, padrao)
        if achados:
            clicar(page, padrao, desc, timeout=30_000)
            page.wait_for_timeout(600)


def buscar_turma(page, codigo: str) -> bool:
    """Busca a disciplina pelo codigo na tela da extraordinaria.

    A tela tem um checkbox que habilita a busca por codigo; sem marca-lo o
    campo de texto fica desabilitado.
    """
    for sel in ("#form\\:checkCodigo", "input[id$='checkCodigo']",
                "input[id*='checkCodigo' i]"):
        try:
            cb = page.locator(sel).first
            if cb.is_visible(timeout=1200) and not cb.is_checked():
                cb.check(timeout=5000)
                page.wait_for_timeout(300)
                break
        except Exception:  # noqa: BLE001
            continue

    campos = ("#form\\:txtCodigo", "input[id$='txtCodigo']",
              "input[id*='codigo' i]:not([type=checkbox])",
              "input[name*='codigo' i]:not([type=checkbox])")
    for sel in campos:
        try:
            campo = page.locator(sel).first
            if campo.is_visible(timeout=1200):
                campo.fill(codigo, timeout=8000)
                for bsel in ("#form\\:buscar", "input[id$='buscar']",
                             "input[value='Buscar']"):
                    try:
                        b = page.locator(bsel).first
                        if b.is_visible(timeout=1000):
                            b.click(timeout=TIMEOUT_PADRAO)
                            page.wait_for_timeout(900)
                            return True
                    except Exception:  # noqa: BLE001
                        continue
                clicar(page, r"^\s*Buscar\s*$", "Buscar", timeout=TIMEOUT_PADRAO)
                page.wait_for_timeout(900)
                return True
        except Exception:  # noqa: BLE001
            continue
    log(f"  campo de busca por codigo nao encontrado para {codigo}", "aviso")
    return False


# Na extraordinaria a matricula e direta: cada linha tem um link
# "Selecionar turma" que ja efetiva a solicitacao. Nao existe carrinho nem
# botao "Adicionar Turmas" -- esse e o fluxo da matricula REGULAR.
JS_SELECIONAR_TURMA = """
([codigo, turma]) => {
  const norm = s => (s || '').toUpperCase().replace(/\\s+/g, ' ').trim();
  const cod = norm(codigo), tur = norm(turma);
  const tabela = document.getElementById('lista-turmas-extra');
  const linhas = (tabela || document).querySelectorAll('tr');
  let disciplinaAtual = '';
  for (const linha of linhas) {
    const txt = norm(linha.innerText);
    // linhas de cabecalho carregam o codigo da disciplina
    if (linha.classList.contains('disciplina') || /^[A-Z]{2,5}\\d{3,5}\\b/.test(txt)) {
      if (txt.includes(cod)) disciplinaAtual = cod;
      else if (/^[A-Z]{2,5}\\d{3,5}\\b/.test(txt)) disciplinaAtual = '';
    }
    const daDisciplina = disciplinaAtual === cod || txt.includes(cod);
    if (!daDisciplina) continue;
    if (tur) {
      // token isolado, para 'A' nao casar dentro de 'ADM' nem '1' dentro de '11'
      const re = new RegExp('(^|[^A-Z0-9])0*' + tur + '([^A-Z0-9]|$)');
      if (!re.test(txt)) continue;
    }
    // o SIGAA instrui a "selecionar a turma clicando no icone correspondente":
    // pode ser <a title=...>, <input type=image> ou uma <img> dentro do link
    const link = linha.querySelector("a[title*='elecionar' i], input[title*='elecionar' i]")
              || linha.querySelector('a[onclick], input[type=image], input[type=submit]')
              || (linha.querySelector('img') ? linha.querySelector('img').closest('a') : null);
    if (!link) continue;
    const oc = link.getAttribute('onclick');
    if (oc) { try { new Function(oc).call(link); return {ok: true, via: 'onclick', txt: txt.slice(0,160)}; } catch (e) {} }
    link.click();
    return {ok: true, via: 'click', txt: txt.slice(0, 160)};
  }
  return {ok: false, motivo: 'linha_nao_encontrada'};
}
"""


def preencher_confirmacao(page, cred: dict) -> bool:
    """Preenche o painel de confirmacao. O SIGAA pede senha e, dependendo do
    caso, data de nascimento OU CPF -- entao detectamos o que existe no DOM."""
    try:
        campo_senha = page.locator("input[type=password]").first
        if not campo_senha.is_visible(timeout=4000):
            return False
    except Exception:  # noqa: BLE001
        return False

    log("  painel de confirmacao detectado; preenchendo", "info")
    opcionais = [
        (("input[id*=':Data' i]", "input[id*='nascimento' i]"), "SIGAA_NASC",
         "data de nascimento"),
        (("input[id*=':cpf' i]", "input[id*='cpf' i]", "input[name*='cpf' i]"),
         "SIGAA_CPF", "CPF"),
    ]
    for seletores, chave, rotulo in opcionais:
        for sel in seletores:
            try:
                c = page.locator(sel).first
                if c.is_visible(timeout=800):
                    if cred.get(chave):
                        c.fill(cred[chave], timeout=5000)
                        log(f"    {rotulo} preenchido")
                    else:
                        log(f"    tela pede {rotulo} mas o .env nao tem {chave}",
                            "erro")
                    break
            except Exception:  # noqa: BLE001
                continue

    campo_senha.fill(cred.get("SIGAA_PASS", ""), timeout=8000)

    # O submit real e <input type=submit id="...:btnConfirmar"
    # value="Confirmar Matricula">. Os botoes "Enviar"/"Cancelar" que aparecem
    # no HTML pertencem a um overlay YUI de "Aguarde...", NAO ao formulario.
    # Clicamos por JS: numa pagina lenta o is_visible() do Playwright falha e
    # o botao fica sem ser acionado, que foi o que custou as 10h32.
    r = page.evaluate("""() => {
      const cand = document.querySelector(
        "input[type=submit][id$=':btnConfirmar'], "
        + "input[type=submit][name$=':btnConfirmar']");
      const porValor = [...document.querySelectorAll('input[type=submit]')]
        .find(e => /confirmar\\s+matr/i.test(e.value || ''));
      const b = cand || porValor;
      if (!b) return {ok: false, motivo: 'sem_botao'};
      if (/cancel|sair|voltar/i.test(b.value || '')) return {ok:false, motivo:'so_cancelar'};
      b.click();
      return {ok: true, rotulo: (b.value || '').trim(), id: b.id};
    }""")

    if not r.get("ok"):
        log(f"    NAO achei o botao de envio ({r.get('motivo')}) - assuma na janela",
            "erro")
        return False

    log(f"    submetido via '{r.get('rotulo')}' (id {r.get('id')})", "ok")

    # O POST final e o que mais morre sob carga: o clique sai, o servidor nao
    # responde e a tela fica parada (parece "botao nao clicavel"). Em vez de
    # desistir e refazer o fluxo todo, insistimos NO MESMO formulario, que ja
    # esta preenchido e com a turma reservada na tela.
    for tentativa in range(1, 9):
        limite = time.time() + 20
        while time.time() < limite:
            try:
                page.wait_for_timeout(1500)
                if "confirme seus dados" not in texto_pagina(page).lower():
                    log("    servidor respondeu; saiu da confirmacao", "ok")
                    return True
            except Exception:  # noqa: BLE001
                pass
        log(f"    sem resposta; reclicando Confirmar ({tentativa}/8)", "aviso")
        try:
            reclique = page.evaluate("""() => {
              const b = document.querySelector(
                "input[type=submit][id$=':btnConfirmar'], "
                + "input[type=submit][name$=':btnConfirmar']");
              if (!b) return false;
              b.click();
              return true;
            }""")
            if not reclique:
                log("    o formulario sumiu da tela; abandonando", "aviso")
                return False
        except Exception:  # noqa: BLE001
            return False

    log("    nao obtive resposta apos 8 recliques", "erro")
    return True


def normalizar_alvos(cfg: dict) -> list[dict]:
    """Aceita `turma: "04"` ou `turmas: ["04","02"]` e devolve sempre uma lista
    de turmas em ordem de preferencia."""
    alvos = []
    for t in cfg["turmas"]:
        opcoes = t.get("turmas") or ([t["turma"]] if t.get("turma") else [])
        alvos.append({
            "codigo": t["codigo"],
            "nome": t.get("nome", ""),
            "turmas": [str(x).strip() for x in opcoes if str(x).strip()],
        })
    return alvos


def matricular_disciplina(page, alvo: dict, cred: dict, de_verdade: bool) -> str:
    """Tenta as turmas da disciplina em ordem, parando na primeira que entrar."""
    ultimo = "sem_turmas_configuradas"
    for i, turma in enumerate(alvo["turmas"], 1):
        if i > 1:
            log(f"  {alvo['codigo']}: tentando alternativa T{turma}", "aviso")
            if not abrir_tela_matricula(page):
                return "tela_indisponivel"
            seguir_avisos_matricula(page)
        ultimo = matricular_turma(page, alvo["codigo"], turma, cred, de_verdade)
        if ultimo in ("matriculada", "ja_matriculado"):
            return ultimo
        # so vale tentar outra turma se o problema foi vaga/lugar, nao sistema
        if ultimo not in ("sem_vaga", "linha_nao_encontrada", "nao_encontrada"):
            return ultimo
    return ultimo


def matricular_turma(page, codigo: str, turma: str, cred: dict,
                     de_verdade: bool) -> str:
    """Matricula UMA turma, do inicio ao fim. Devolve o motivo/desfecho."""
    rotulo = f"{codigo} T{turma}"

    if not buscar_turma(page, codigo):
        return "busca_indisponivel"

    # evidencia do que a busca devolveu: e o unico registro do que estava na
    # tela no instante da disputa
    capturar(page, f"busca-{codigo}-T{turma}")

    r = page.evaluate(JS_SELECIONAR_TURMA, [codigo, turma])
    if not r.get("ok"):
        log(f"  [{rotulo}] {r.get('motivo', '?')}", "erro")
        return r.get("motivo", "nao_encontrada")

    log(f"  [{rotulo}] turma selecionada ({r.get('via')}) -> "
        f"{r.get('txt', '')[:80]}", "ok")
    page.wait_for_timeout(900)
    capturar(page, f"selecionou-{codigo}-{turma}")

    if not de_verdade:
        log(f"  [{rotulo}] ENSAIO: parando antes de confirmar.", "aviso")
        return "ensaio_parou_antes_de_confirmar"

    enviou = preencher_confirmacao(page, cred)
    capturar(page, f"resultado-{codigo}-{turma}")

    txt = texto_pagina(page).lower()
    if not enviou or "confirme seus dados" in txt:
        # ficou parado na tela de confirmacao: nada foi efetivado
        log(f"  [{rotulo}] parou na confirmacao SEM enviar", "erro")
        return "confirmacao_nao_enviada"
    if any(m in txt for m in ("realizada com sucesso", "matrícula realizada",
                              "matricula realizada", "solicitação de matrícula",
                              "efetuada com sucesso", "matriculado com sucesso",
                              "operação realizada")):
        log(f"  [{rotulo}] MATRICULADO", "ok")
        return "matriculada"
    if "já" in txt and "matriculado" in txt:
        return "ja_matriculado"
    if "não há vagas" in txt or "sem vagas" in txt or "vagas esgotadas" in txt:
        return "sem_vaga"
    log(f"  [{rotulo}] desfecho incerto - confira a tela", "aviso")
    return "incerto"


def tentar_matricula(page, cfg: dict, cred: dict, de_verdade: bool,
                     feitas: set[str]) -> dict:
    """Uma passada por todas as turmas pendentes. `feitas` evita repetir o que
    ja deu certo quando o laco de retry roda de novo."""
    resultados: dict[str, str] = {}
    pendentes = [t for t in normalizar_alvos(cfg) if t["codigo"] not in feitas]
    if not pendentes:
        return {"status": "sucesso", "turmas": {k: "matriculada" for k in feitas}}

    for alvo in pendentes:
        rotulo = f"{alvo['codigo']} ({'/'.join(alvo['turmas'])})"
        if not abrir_tela_matricula(page):
            resultados[rotulo] = "tela_indisponivel"
            return {"status": "menu_indisponivel", "turmas": resultados}

        erro = estado_pagina(page)
        if erro:
            capturar(page, f"erro-{erro}")
            resultados[rotulo] = erro
            return {"status": erro, "turmas": resultados}

        seguir_avisos_matricula(page)
        try:
            resultados[rotulo] = matricular_disciplina(page, alvo, cred,
                                                       de_verdade)
        except Exception as e:  # noqa: BLE001
            log(f"  [{rotulo}] excecao: {type(e).__name__}: {e}", "erro")
            resultados[rotulo] = "excecao"
        if resultados[rotulo] in ("matriculada", "ja_matriculado"):
            feitas.add(alvo["codigo"])

    todas_ok = all(v in ("matriculada", "ja_matriculado")
                   for v in resultados.values())
    if todas_ok:
        return {"status": "sucesso", "turmas": resultados}
    if any(v in ("matriculada", "ja_matriculado") for v in resultados.values()):
        return {"status": "parcial", "turmas": resultados}
    return {"status": "nenhuma_turma_marcada", "turmas": resultados}


# ---------------------------------------------------------------- main

# Erros transitorios: vale insistir. Os demais exigem olho humano.
# "parcial" entra aqui de proposito: algumas turmas deram certo e as outras
# merecem nova tentativa (as ja feitas ficam registradas e nao se repetem).
TRANSITORIOS = {"fora_do_periodo", "erro_generico", "manutencao", "indisponivel",
                "gateway", "lotado", "viewstate_expirado", "sessao_expirada",
                "menu_indisponivel", "nenhuma_turma_marcada", "excecao",
                "parcial"}


def main() -> int:
    ap = argparse.ArgumentParser(description="Bot de matricula extraordinaria UnB")
    ap.add_argument("--ensaio", action="store_true",
                    help="navega e mapeia a interface, mas NAO confirma nada")
    ap.add_argument("--agora", action="store_true",
                    help="nao espera o horario; dispara imediatamente")
    ap.add_argument("--hora", help="sobrescreve o horario de disparo (HH:MM:SS)")
    args = ap.parse_args()

    cfg = carregar_config()
    cred = carregar_credenciais()
    de_verdade = bool(cfg.get("confirmar_de_verdade", True)) and not args.ensaio

    if not cfg.get("turmas"):
        log("config.json nao tem nenhuma turma alvo. Preencha antes de rodar.",
            "erro")
        return 1
    exemplos = [t for t in cfg["turmas"] if "EXEMPLO" in (t.get("nome") or "").upper()]
    if exemplos and de_verdade:
        log("config.json ainda tem turmas de EXEMPLO. Troque pelas suas antes "
            "de rodar em producao (use turmas.py para achar os codigos).", "erro")
        return 1

    log("=" * 62, "forte")
    log("BOT DE MATRICULA EXTRAORDINARIA - UnB/SIGAA", "forte")
    log(f"modo: {'ENSAIO (nao confirma)' if not de_verdade else 'PRODUCAO'}",
        "aviso" if not de_verdade else "forte")
    log(f"disciplinas alvo: {len(cfg['turmas'])}", "info")
    for t in normalizar_alvos(cfg):
        log(f"   - {t['codigo']} {t['nome']} "
            f"(turmas na ordem: {', '.join(t['turmas']) or '?'})")
    log("=" * 62, "forte")

    offset = offset_servidor()

    hhmmss = args.hora or cfg.get("hora_disparo", "10:00:00")
    hoje = agora_servidor(offset).date()
    alvo = datetime.combine(hoje, datetime.strptime(hhmmss, "%H:%M:%S").time())
    margem = float(cfg.get("margem_disparo_ms", 400)) / 1000.0
    disparo = alvo - timedelta(seconds=margem)

    if args.agora:
        log("--agora: pulando a espera.", "aviso")
    elif agora_servidor(offset) > alvo:
        log(f"Ja passou das {hhmmss}. Executando imediatamente.", "aviso")
    else:
        log(f"Disparo agendado para {disparo:%H:%M:%S.%f}"[:-3] +
            f" (hora do servidor; {margem*1000:.0f}ms antes de {hhmmss})", "forte")

    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            user_data_dir=str(PERFIL),
            headless=False,
            viewport={"width": 1500, "height": 950},
            args=["--disable-blink-features=AutomationControlled"],
        )
        ctx.set_default_timeout(TIMEOUT_PADRAO)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        # O botao "Confirmar Matricula" tem
        #   onclick="return confirm('Deseja realmente matricular-se...')"
        # e o Playwright DESCARTA dialogos por padrao. Sem este handler o
        # confirm() devolve false, o onclick devolve false e o formulario
        # nunca e submetido - o clique sai e nada acontece.
        def _aceitar_dialogo(d):
            log(f"  dialogo do navegador: '{d.message[:70]}' -> aceitando", "ok")
            try:
                d.accept()
            except Exception:  # noqa: BLE001
                pass

        page.on("dialog", _aceitar_dialogo)
        ctx.on("page", lambda p: p.on("dialog", _aceitar_dialogo))

        try:
            # o servidor pode estar recusando conexao justamente agora:
            # insistir no login e melhor do que abortar a corrida
            for t in range(1, 21):
                try:
                    if fazer_login(page, cred):
                        break
                except Exception as e:  # noqa: BLE001
                    log(f"login lancou {type(e).__name__}", "aviso")
                log(f"login falhou; nova tentativa ({t}/20)", "aviso")
                time.sleep(4)
            else:
                log("Nao consegui autenticar em 20 tentativas. Abortando.", "erro")
                return 1

            if not verificar_bloqueios(page) and de_verdade:
                log("Resolva o bloqueio acima e rode de novo.", "erro")
                log("O navegador fica aberto. Enter aqui depois de resolver.",
                    "aviso")
                try:
                    input()
                except (EOFError, KeyboardInterrupt):
                    return 1
                verificar_bloqueios(page)

            antec = int(cfg.get("antecedencia_login_min", 25))
            if not args.agora and agora_servidor(offset) < disparo:
                inicio_espera = disparo - timedelta(minutes=antec)
                if agora_servidor(offset) < inicio_espera:
                    log(f"Logado. Aguardando ate T-{antec}min "
                        f"({inicio_espera:%H:%M:%S}) antes dos pings.", "info")
                    dormir_ate(inicio_espera, offset, "inicio do keep-alive")
                manter_viva(page, disparo, offset)
                dormir_ate(disparo, offset, "DISPARO")

            log("=" * 62, "forte")
            log(">>> DISPARANDO <<<", "forte")
            log("=" * 62, "forte")

            max_tent = int(cfg.get("max_tentativas", 150))
            intervalo = float(cfg.get("intervalo_retry_s", 0.5))
            t_inicio = time.time()
            resultado = {"status": "nao_executado"}
            feitas: set[str] = set()

            for tent in range(1, max_tent + 1):
                log(f"--- tentativa {tent}/{max_tent} "
                    f"(t+{time.time() - t_inicio:.1f}s) ---", "info")
                try:
                    resultado = tentar_matricula(page, cfg, cred, de_verdade,
                                                 feitas)
                except Exception as e:  # noqa: BLE001
                    log(f"excecao: {type(e).__name__}: {e}", "erro")
                    traceback.print_exc()
                    resultado = {"status": "excecao"}

                st = resultado["status"]
                if st == "sucesso":
                    log("SUCESSO. Confira o comprovante na janela.", "ok")
                    break
                if st not in TRANSITORIOS:
                    log(f"Status '{st}' exige revisao humana. Parando o retry.",
                        "aviso")
                    break
                if not de_verdade:
                    break

                # backoff: rapido na virada das 10h, mais lento se o erro persiste
                decorrido = time.time() - t_inicio
                espera = intervalo if decorrido < 45 else min(intervalo * 6, 5.0)
                log(f"  status '{st}' - nova tentativa em {espera:.1f}s", "aviso")
                time.sleep(espera)

            (LOGS / "resultado.json").write_text(
                json.dumps({"quando": datetime.now().isoformat(),
                            "resultado": resultado}, ensure_ascii=False, indent=2),
                encoding="utf-8")

            log("=" * 62, "forte")
            log(f"RESULTADO: {resultado['status']}", "forte")
            for k, v in (resultado.get("turmas") or {}).items():
                log(f"   {k}: {v}")
            log(f"Evidencias em: {LOGS}", "info")
            log("=" * 62, "forte")

            log("Navegador segue aberto para voce conferir/assumir. "
                "Enter aqui para fechar.", "aviso")
            try:
                input()
            except (EOFError, KeyboardInterrupt):
                pass
            return 0 if resultado["status"] == "sucesso" else 2

        finally:
            try:
                ctx.close()
            except Exception:  # noqa: BLE001
                pass


if __name__ == "__main__":
    sys.exit(main())
