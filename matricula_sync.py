"""Le a matricula REAL do aluno no SIGAA (Atestado de Matricula) e atualiza o
`cursando` do dados_aluno.json — para a agenda refletir o que esta de fato
matriculado, inclusive mudancas feitas na mao no SIGAA.

Descoberto 13/08/2026: o item de menu "Emitir Atestado de Matricula" e um
JSCookMenu sem onclick inline; um clique sintetico (dispatchEvent) no elemento
navega para o atestado, que lista em colunas:
  [codigo, "NOME DOCENTE Tipo: ... Local: <local>", turma, STATUS, horario]

Descoberto 15/12/2026: o atestado so lista o que segue MATRICULADO. Disciplina
consolidada (aprovada/reprovada) SOME dele — e saia do `cursando` sem entrar em
`aprovadas` (ENE0066 aprovada sumiu do app). Por isso a sincronizacao tambem le
"Consultar Minhas Notas" (Relatorio de Notas): uma `table.tabelaRelatorio` por
semestre, <caption> = periodo, colunas Codigo | Disciplina | Nota 1..n |
Resultado | Faltas | Situacao. Linha de disciplina sem nota vem com MENOS
celulas (sem as de nota), entao: codigo = 1a celula, situacao = ULTIMA.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import unicodedata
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

# item de menu (JSCookMenu): o <tr class="ThemeOfficeMenuItem"> tem os handlers;
# o regex ancorado acha a celula-folha, nao a tabela do menu inteiro
_JS_ABRIR_NOTAS = r"""() => {
    const td=[...document.querySelectorAll('td')]
        .find(e=>/^\s*Consultar Minhas Notas\s*$/i.test(e.textContent||''));
    if(!td) return 'sem_item';
    const alvo = td.closest('tr') || td;
    ['mousedown','mouseup','click'].forEach(t=>alvo.dispatchEvent(
        new MouseEvent(t,{bubbles:true,cancelable:true,view:window})));
    return 'clicado';
}"""

_JS_NOTAS = r"""() => [...document.querySelectorAll('table.tabelaRelatorio')].map(t => ({
    periodo: ((t.caption && t.caption.innerText) || '').replace(/\s+/g,' ').trim(),
    linhas: [...t.rows].filter(r => !r.querySelector('th'))
        .map(r => [...r.cells].map(c => (c.innerText || '').replace(/\s+/g,' ').trim()))
}))"""

_RE_COD = re.compile(r"^[A-Z]{2,5}\d{3,5}$")
_RE_PER = re.compile(r"^\d{4}\.\d$")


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


# ---------------------------------------------------------------- Minhas Notas
def abrir_notas(page) -> bool:
    """Vai ao portal do discente e abre "Consultar Minhas Notas". True se chegou
    no Relatorio de Notas (ao menos uma tabela de semestre)."""
    try:
        bot.ir_para(page, URL_PORTAL_DISC, tentativas=3)
    except Exception:  # noqa: BLE001
        pass
    bot.resolver_intersticiais(page)
    page.wait_for_timeout(700)
    if page.evaluate(_JS_ABRIR_NOTAS) != "clicado":
        return False
    try:
        page.wait_for_selector("table.tabelaRelatorio", state="attached", timeout=45000)
    except Exception:  # noqa: BLE001
        bot.resolver_intersticiais(page)
    return bool(page.evaluate(
        "() => document.querySelectorAll('table.tabelaRelatorio').length"))


def _sem_acento(s) -> str:
    s = unicodedata.normalize("NFD", str(s or ""))
    return "".join(ch for ch in s if not unicodedata.combining(ch)).upper().strip()


def resultado(situacao) -> str | None:
    """Situacao do SIGAA -> aprovado | reprovado | trancado | cancelado | None.
    None = sem resultado final ("--", MATRICULADO, vazio ou desconhecida): na
    duvida NAO conta como aprovada."""
    s = _sem_acento(situacao)
    if s.startswith(("APROVAD", "APROVEITAD", "DISPENSAD", "CUMPRIU")):
        return "aprovado"
    if s.startswith("REPROVAD"):
        return "reprovado"
    if s.startswith("TRANCAD"):
        return "trancado"
    if s.startswith(("CANCELAD", "EXCLUID", "DESISTENCIA", "INDEFERID")):
        return "cancelado"
    return None


def interpretar_notas(tabelas) -> list[dict]:
    """Saida crua do _JS_NOTAS -> [{periodo, codigo, nome, situacao, resultado}].
    Ignora o que nao for linha de disciplina (codigo invalido, < 3 celulas)."""
    out = []
    for t in (tabelas if isinstance(tabelas, list) else []):
        if not isinstance(t, dict):
            continue
        per = str(t.get("periodo") or "").strip()
        per = per if _RE_PER.match(per) else ""
        linhas = t.get("linhas")
        for c in (linhas if isinstance(linhas, list) else []):
            if not isinstance(c, list) or len(c) < 3:
                continue
            c = [str(x if x is not None else "").strip() for x in c]
            cod = c[0].upper()
            if not _RE_COD.match(cod):
                continue
            out.append({"periodo": per, "codigo": cod, "nome": c[1],
                        "situacao": c[-1], "resultado": resultado(c[-1])})
    return out


def ler_notas(page) -> list[dict]:
    """Le o Relatorio de Notas (todas as disciplinas de todos os semestres).
    Lanca RuntimeError se nao conseguir abrir/ler (o chamador NAO grava)."""
    if not abrir_notas(page):
        raise RuntimeError("nao abri o relatorio de notas")
    notas = interpretar_notas(page.evaluate(_JS_NOTAS))
    if not notas:
        raise RuntimeError("relatorio de notas aberto, mas sem disciplinas")
    return notas


def aprovadas_no_relatorio(notas) -> set[str]:
    return {n["codigo"] for n in (notas or [])
            if isinstance(n, dict) and n.get("resultado") == "aprovado" and n.get("codigo")}


def _gravar_json(p: Path, dados: dict) -> None:
    """Grava inteiro ou nada: escreve ao lado (dados/*.tmp, fora do git) e troca."""
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def aplicar_notas(dados_path: str | Path, notas: list[dict], backup: bool = True) -> dict:
    """Lanca em `aprovadas` o que o SIGAA da como APROVADO e tira do `cursando`
    o que ja foi aprovado. So ACRESCENTA aprovadas: nunca remove (o historico
    local pode ter aproveitamento/equivalencia que o relatorio nao lista).
    Reprovacao nao muda nada aqui. So grava se algo mudou (com backup)."""
    if not notas:
        raise RuntimeError("relatorio de notas vazio; nao vou gravar")
    p = Path(dados_path)
    dados = json.loads(p.read_text(encoding="utf-8"))
    aprov = dados.get("aprovadas", [])
    if not isinstance(aprov, list):
        raise RuntimeError("'aprovadas' malformado no arquivo; nao vou mexer")
    ja = {c.strip().upper() for c in aprov if isinstance(c, str)}
    sigaa = aprovadas_no_relatorio(notas)
    novas = sorted(sigaa - ja)
    cursando = dados.get("cursando") if isinstance(dados.get("cursando"), dict) else {}
    sai = sorted(c for c in cursando if isinstance(c, str) and c.strip().upper() in sigaa)
    # resultado final (nao aprovado) no semestre mais recente para algo que o app
    # ainda acha em curso: so AVISA (pode ser a mesma materia refeita agora)
    pers = sorted({n["periodo"] for n in notas if n.get("periodo")})
    ult = pers[-1] if pers else None
    ultimo = {n["codigo"]: n for n in notas if ult and n.get("periodo") == ult}
    final_em_curso = [{"codigo": c, "situacao": ultimo[c.strip().upper()]["situacao"]}
                      for c in sorted(cursando) if isinstance(c, str) and c not in sai
                      and (ultimo.get(c.strip().upper()) or {}).get("resultado")
                      in ("reprovado", "trancado", "cancelado")]
    resumo = {"mudou": bool(novas or sai), "novas_aprovadas": novas,
              "saem_do_cursando": sai, "resultado_final_em_curso": final_em_curso,
              "periodo_mais_recente": ult, "aprovadas_sigaa": len(sigaa)}
    if not resumo["mudou"]:
        return resumo
    if backup:
        try:
            shutil.copy2(p, p.with_suffix(".json.bak"))
        except Exception:  # noqa: BLE001
            pass
    dados["aprovadas"] = aprov + novas
    if sai:
        dados["cursando"] = {k: v for k, v in cursando.items() if k not in sai}
    dados["_notas_aplicadas_em"] = datetime.now().isoformat(timespec="seconds")
    _gravar_json(p, dados)
    return resumo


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


def aplicar_cursando(dados_path: str | Path, matriculas: list[dict],
                     excluir=None, backup: bool = True) -> dict:
    """Substitui a chave `cursando` do dados_aluno.json pela matricula lida.
    Preserva o resto do arquivo, faz backup e devolve um resumo das mudancas.
    So grava se `matriculas` for plausivel (>=1, com codigo e horario).
    `excluir`: codigos que o Relatorio de Notas ja da como APROVADO — nao voltam
    para o `cursando` mesmo que o atestado ainda os liste."""
    p = Path(dados_path)
    dados = json.loads(p.read_text(encoding="utf-8"))
    antigo = dict(dados.get("cursando", {}))

    validas = [m for m in matriculas if m.get("codigo") and m.get("horario")]
    if not validas:
        raise RuntimeError("leitura vazia/implausivel; nao vou sobrescrever")

    excl = {str(c).strip().upper() for c in (excluir or ())}
    excluidas = sorted({m["codigo"] for m in validas if m["codigo"].upper() in excl})
    novo = {}
    for m in validas:
        cod = m["codigo"]
        if cod.upper() in excl:
            continue
        nome = _nome_limpo(cod, (antigo.get(cod) or {}).get("nome"))
        novo[cod] = {"turma": m["turma"], "horario": m["horario"],
                     "nome": nome, "local": m["local"]}

    if novo == antigo:
        return {"mudou": False, "adicionadas": [], "removidas": [],
                "total": len(novo), "excluidas_aprovadas": excluidas}

    if backup:
        try:
            shutil.copy2(p, p.with_suffix(".json.bak"))
        except Exception:  # noqa: BLE001
            pass
    dados["cursando"] = novo
    dados["_cursando_sincronizado_em"] = datetime.now().isoformat(timespec="seconds")
    _gravar_json(p, dados)

    return {"mudou": True,
            "adicionadas": sorted(set(novo) - set(antigo)),
            "removidas": sorted(set(antigo) - set(novo)),
            "total": len(novo), "excluidas_aprovadas": excluidas}


def sincronizar(page, dados_path: str | Path, notas: bool = True) -> dict:
    """Ja logado: le o atestado (o que esta MATRICULADO) e, com `notas`, o
    Relatorio de Notas (o que ja foi APROVADO), e grava os dois.
    `ok` = o atestado foi lido e aplicado (o plano armado depende disso); o
    resultado das notas vai em `notas` e nunca derruba o do atestado. As duas
    leituras vem antes das gravacoes, e um sync faz no maximo UM backup.
    Ordem das gravacoes: NOTAS PRIMEIRO. So depois que a aprovada esta gravada
    em `aprovadas` o atestado pode deixa-la fora do `cursando` — se a gravacao
    das notas falhar, nada e excluido (senao a materia sumiria dos dois)."""
    out: dict = {"ok": False}
    try:
        mats = ler_matricula(page)
    except Exception as e:  # noqa: BLE001
        mats, out["erro"] = None, f"{type(e).__name__}: {e}"
    lidas = None
    if notas:
        try:
            lidas = ler_notas(page)
        except Exception as e:  # noqa: BLE001
            out["notas"] = {"ok": False, "erro": f"{type(e).__name__}: {e}"}
    gravou, excluir = False, set()
    if lidas:
        try:
            r = aplicar_notas(dados_path, lidas)
            out["notas"] = {"ok": True, **r}
            gravou = bool(r.get("mudou"))
            excluir = aprovadas_no_relatorio(lidas)     # ja estao em `aprovadas` no disco
        except Exception as e:  # noqa: BLE001
            out["notas"] = {"ok": False, "erro": f"{type(e).__name__}: {e}"}
    if mats is not None:
        try:
            r = aplicar_cursando(dados_path, mats, excluir=excluir, backup=not gravou)
            out.update(ok=True, resumo=r)
        except Exception as e:  # noqa: BLE001
            out["erro"] = f"{type(e).__name__}: {e}"
    return out
