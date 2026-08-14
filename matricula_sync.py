"""Le a matricula REAL do aluno no SIGAA (Atestado de Matricula) e atualiza o
`cursando` do dados_aluno.json — para a agenda refletir o que esta de fato
matriculado, inclusive mudancas feitas na mao no SIGAA.

Descoberto 13/08/2026: o item de menu "Emitir Atestado de Matricula" e um
JSCookMenu sem onclick inline; um clique sintetico (dispatchEvent) no elemento
navega para o atestado, que lista em colunas:
  [codigo, "NOME DOCENTE Tipo: ... Local: <local>", turma, STATUS, horario]
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path

import bot

URL_PORTAL_DISC = "https://sigaa.unb.br/sigaa/portais/discente/discente.jsf"

_JS_ABRIR_ATESTADO = r"""() => {
    const td=[...document.querySelectorAll('td')]
        .find(e=>/Emitir Atestado de Matr[ií]cula/i.test(e.textContent||''));
    if(!td) return 'sem_item';
    const alvo = td.closest('a') || td.parentElement || td;
    ['mousedown','mouseup','click'].forEach(t=>alvo.dispatchEvent(
        new MouseEvent(t,{bubbles:true,cancelable:true,view:window})));
    try{ td.click(); }catch(e){}
    return 'clicado';
}"""

_JS_LINHAS = r"""() => [...document.querySelectorAll('tr')]
    .map(tr=>[...tr.querySelectorAll('td,th')].map(td=>td.innerText.replace(/\s+/g,' ').trim()))
    .filter(c=>c.length>=5 && /^[A-Z]{2,5}\d{3,5}$/.test(c[0]))"""


def abrir_atestado(page) -> bool:
    """Vai ao portal do discente e aciona o atestado. True se chegou numa
    pagina com linhas de disciplina matriculada."""
    try:
        bot.ir_para(page, URL_PORTAL_DISC, tentativas=3)
    except Exception:  # noqa: BLE001
        pass
    bot.resolver_intersticiais(page)
    page.wait_for_timeout(700)
    if page.evaluate(_JS_ABRIR_ATESTADO) != "clicado":
        return False
    try:
        page.wait_for_load_state("domcontentloaded", timeout=45000)
    except Exception:  # noqa: BLE001
        pass
    page.wait_for_timeout(1500)
    bot.resolver_intersticiais(page)
    page.wait_for_timeout(500)
    return bool(page.evaluate(_JS_LINHAS))


def ler_matricula(page) -> list[dict]:
    """[{codigo, turma, nome, horario, local}] das disciplinas MATRICULADAS.
    Lanca RuntimeError se nao conseguir abrir/ler (o chamador NAO deve gravar)."""
    if not abrir_atestado(page):
        raise RuntimeError("nao abri o atestado de matricula")
    linhas = page.evaluate(_JS_LINHAS)
    out, vistos = [], set()
    for c in linhas:
        codigo = c[0].upper()
        status = c[3] if len(c) > 3 else ""
        if "MATRICULAD" not in status.upper():   # ignora indeferida/em espera/etc
            continue
        if codigo in vistos:
            continue
        vistos.add(codigo)
        turma = re.sub(r"\D", "", c[2]) or c[2].strip()
        horario = re.sub(r"\s*\([^)]*\)", "", c[4]).strip() if len(c) > 4 else ""
        blob = c[1]
        mloc = re.search(r"Local:\s*(.+)$", blob)
        local = mloc.group(1).strip() if mloc else ""
        # nome = trecho antes do docente/"Tipo:"; melhor pegar limpo do catalogo,
        # mas guardamos o bruto como fallback (o chamador refina).
        nome_bruto = re.split(r"\s+Tipo:", blob)[0].strip()
        out.append({"codigo": codigo, "turma": turma, "horario": horario,
                    "local": local, "nome_bruto": nome_bruto})
    if not out:
        raise RuntimeError("atestado aberto, mas sem disciplinas matriculadas")
    return out


def _nome_limpo(codigo: str, nome_atual: str | None) -> str:
    """Nome bonito: mantem o que ja havia no dados; senao busca no catalogo
    publico (sem login)."""
    if nome_atual:
        return nome_atual
    try:
        import prereq
        info = prereq.consultar(codigo)
        if info and info.get("nome"):
            return info["nome"].title()
    except Exception:  # noqa: BLE001
        pass
    return codigo


def aplicar_cursando(dados_path: str | Path, matriculas: list[dict]) -> dict:
    """Substitui a chave `cursando` do dados_aluno.json pela matricula lida.
    Preserva o resto do arquivo, faz backup e devolve um resumo das mudancas.
    So grava se `matriculas` for plausivel (>=1, com codigo e horario)."""
    p = Path(dados_path)
    dados = json.loads(p.read_text(encoding="utf-8"))
    antigo = dict(dados.get("cursando", {}))

    validas = [m for m in matriculas if m.get("codigo") and m.get("horario")]
    if not validas:
        raise RuntimeError("leitura vazia/implausivel; nao vou sobrescrever")

    novo = {}
    for m in validas:
        cod = m["codigo"]
        nome = _nome_limpo(cod, (antigo.get(cod) or {}).get("nome"))
        novo[cod] = {"turma": m["turma"], "horario": m["horario"],
                     "nome": nome, "local": m["local"]}

    if novo == antigo:
        return {"mudou": False, "adicionadas": [], "removidas": [],
                "total": len(novo)}

    # backup antes de gravar
    try:
        shutil.copy2(p, p.with_suffix(".json.bak"))
    except Exception:  # noqa: BLE001
        pass
    dados["cursando"] = novo
    dados["_cursando_sincronizado_em"] = datetime.now().isoformat(timespec="seconds")
    p.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")

    return {"mudou": True,
            "adicionadas": sorted(set(novo) - set(antigo)),
            "removidas": sorted(set(antigo) - set(novo)),
            "total": len(novo)}
