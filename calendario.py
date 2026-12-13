"""Calendário de matrícula (fonte: PDFs oficiais da SAA) e o modo do robô.

As datas de cada semestre ficam em `dados/calendarios/<periodo>.json`, gerado
por `calendario_saa.py` a partir dos PDFs (ou preenchido à mão). Este módulo só
lê esses arquivos — nunca acessa a rede.

Modo do robô:
- "matricula"    — há janela aberta de 1ª etapa, rematrícula ou extraordinária;
- "planejamento" — qualquer outro momento: escolher matérias e montar a grade
                   do próximo semestre.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
DIR = RAIZ / "dados" / "calendarios"

# tipo -> (nome, o que significa para o aluno)
TIPOS = {
    "solicitacao": ("Matrícula (1ª etapa)",
                    "pedido com processamento por prioridade; chegar primeiro não dá vantagem"),
    "resultado": ("Resultado da matrícula", "sai em Meu Plano de Matrículas"),
    "rematricula": ("Rematrícula", "2ª chance, também com processamento"),
    "resultado_rematricula": ("Resultado da rematrícula", "sai em Meu Plano de Matrículas"),
    "extraordinaria": ("Matrícula Extraordinária",
                       "vaga direta por ordem de chegada; irreversível"),
    "retirada": ("Retirada de disciplina", "uma vez por turma; derruba correquisito junto"),
    "aulas": ("Período de aulas", ""),
    "trancamento_parcial": ("Trancamento parcial", "por componente"),
    "trancamento_geral": ("Trancamento geral", "semestre inteiro"),
}
MATRICULA = ("solicitacao", "rematricula", "extraordinaria")
PONTUAIS = ("resultado", "resultado_rematricula")


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


# ------------------------------------------------------------- arquivos
def periodos() -> list[str]:
    if not DIR.exists():
        return []
    out = []
    for p in DIR.glob("*.json"):
        if p.stem.count(".") == 1 and p.stem.replace(".", "").isdigit():
            out.append(p.stem)
    return sorted(out, key=lambda s: tuple(int(x) for x in s.split(".")))


def carregar(periodo: str) -> dict | None:
    p = DIR / f"{periodo}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def salvar(cal: dict) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    p = DIR / f"{cal['periodo']}.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(cal, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def confirmar(periodo: str, janelas: list[dict] | None = None) -> dict:
    """O usuário conferiu (e talvez corrigiu) as datas de um semestre."""
    cal = carregar(periodo) or {"periodo": periodo, "fontes": [], "problemas": []}
    if janelas is not None:
        limpas = []
        for j in janelas:
            if j.get("tipo") not in TIPOS:
                raise ValueError(f"tipo de janela desconhecido: {j.get('tipo')}")
            ini, fim = j.get("inicio"), j.get("fim")
            for v in (ini, fim):
                if v and _dt(v).tzinfo is not None:   # valida o formato
                    raise ValueError("use a hora local de Brasília, sem fuso (ex.: 2027-03-10T14:00)")
            if ini and fim and _dt(ini) > _dt(fim):
                raise ValueError(f"{TIPOS[j['tipo']][0]}: início depois do fim")
            limpas.append({"tipo": j["tipo"], "inicio": ini, "fim": fim})
        if limpas != cal.get("janelas"):
            cal["fonte_manual"] = True
        cal["janelas"] = sorted(limpas, key=lambda j: (j["inicio"] or "", j["tipo"]))
    cal["conferido"] = True
    cal["conferido_em"] = datetime.now().isoformat(timespec="seconds")
    salvar(cal)
    return cal


# ------------------------------------------------------------- consultas
def janelas(agora: datetime | None = None) -> list[dict]:
    """Todas as janelas conhecidas, com nome, ação, período e conferência."""
    out = []
    for per in periodos():
        cal = carregar(per) or {}
        for j in cal.get("janelas", []):
            if not j.get("inicio") or not j.get("fim") or j.get("tipo") not in TIPOS:
                continue
            nome, acao = TIPOS[j["tipo"]]
            out.append({**j, "periodo": per, "nome": f"{nome} {per}",
                        "acao": acao, "conferido": bool(cal.get("conferido"))})
    out.sort(key=lambda j: j["inicio"])
    return out


def janela_aberta(tipo: str, periodo: str | None = None,
                  agora: datetime | None = None) -> dict | None:
    agora = agora or datetime.now()
    for j in janelas():
        if j["tipo"] == tipo and (periodo is None or j["periodo"] == periodo) \
                and _dt(j["inicio"]) <= agora <= _dt(j["fim"]):
            return j
    return None


def situacao(agora: datetime | None = None) -> dict:
    """Modo do robô, janelas abertas e a próxima de matrícula.

    Mantém `abertas` e `proxima` (formato antigo) e acrescenta `modo`, `fase`,
    `proxima_matricula`, `periodo_matricula`, `conferir` e `aviso`.
    """
    agora = agora or datetime.now()
    todas = janelas()
    abertas, futuras = [], []
    for j in todas:
        if j["tipo"] in PONTUAIS or j["tipo"] == "aulas":
            continue
        ini, fim = _dt(j["inicio"]), _dt(j["fim"])
        item = {**j, "segundos_para_fim": int((fim - agora).total_seconds()),
                "segundos_para_inicio": int((ini - agora).total_seconds())}
        if ini <= agora <= fim:
            abertas.append(item)
        elif agora < ini:
            futuras.append(item)
    futuras.sort(key=lambda x: x["segundos_para_inicio"])
    abertas.sort(key=lambda x: (x["tipo"] not in MATRICULA, x["segundos_para_fim"]))
    mat_aberta = next((a for a in abertas if a["tipo"] in MATRICULA), None)
    prox_mat = next((f for f in futuras if f["tipo"] in MATRICULA), None)
    modo = "matricula" if mat_aberta else "planejamento"
    per_mat = (mat_aberta or prox_mat or {}).get("periodo")

    # fase: frase curta do que está acontecendo
    aula = next((j for j in todas if j["tipo"] == "aulas"
                 and _dt(j["inicio"]) <= agora <= _dt(j["fim"])), None)
    if mat_aberta:
        fase = f"{mat_aberta['nome']} aberta"
    elif prox_mat and _dt(prox_mat["inicio"]) - agora < timedelta(days=20) and \
            any(j["tipo"] in MATRICULA and j["periodo"] == prox_mat["periodo"]
                and _dt(j["fim"]) < agora for j in todas):
        fase = f"entre etapas de {prox_mat['periodo']}"
    elif aula:
        fase = f"aulas de {aula['periodo']}"
    else:
        fase = "fora do semestre"

    conferir = sorted({j["periodo"] for j in todas
                       if not j["conferido"] and _dt(j["fim"]) >= agora})
    aviso = None
    if not mat_aberta and not prox_mat:
        aviso = "calendário do próximo semestre ainda não publicado (ou não importado)"
    # as etapas do período em planejamento, em ordem (roteiro da aba Planejar)
    etapas = sorted(({k: j[k] for k in ("tipo", "nome", "inicio", "fim", "conferido")}
                     for j in todas if j["periodo"] == per_mat
                     and (j["tipo"] in MATRICULA or j["tipo"] in PONTUAIS)),
                    key=lambda j: j["inicio"]) if per_mat else []
    return {"agora": agora.isoformat(timespec="seconds"), "modo": modo,
            "fase": fase, "abertas": abertas,
            "proxima": futuras[0] if futuras else None,
            "proxima_matricula": prox_mat, "periodo_matricula": per_mat,
            "etapas": etapas, "conferir": conferir, "aviso": aviso}


# ------------------------------------------------------------- alertas
# antecedências dos avisos antes de abrir uma janela de matrícula
ANTES = (("7d", timedelta(days=7)), ("1d", timedelta(days=1)),
         ("1h", timedelta(hours=1)), ("10m", timedelta(minutes=10)))


def alertas_devidos(agora: datetime, enviados: set[str]) -> list[dict]:
    """Alertas de prazo que devem sair agora (cada chave sai uma vez só).

    Depois de um reinício, só o aviso mais próximo da abertura sai — os mais
    antigos são marcados como enviados sem notificar (não chove 7d+1d+1h).
    """
    out = []
    for j in janelas():
        ini, fim = _dt(j["inicio"]), _dt(j["fim"])
        base = f"{j['periodo']}|{j['tipo']}|{j['inicio']}"
        if j["tipo"] in MATRICULA:
            devidos = [(k, d) for k, d in ANTES if ini - d <= agora < ini]
            if devidos:
                k, d = devidos[-1]             # o mais perto da abertura
                chave = f"{base}|{k}"
                calar = [f"{base}|{k2}" for k2, _ in devidos[:-1]]
                if chave not in enviados:
                    out.append({"chave": chave, "calar": calar, "janela": j,
                                "quando": "antes", "falta": ini - agora})
            if ini <= agora <= min(fim, ini + timedelta(minutes=30)):
                chave = f"{base}|abriu"
                if chave not in enviados:
                    out.append({"chave": chave, "calar": [], "janela": j,
                                "quando": "abriu", "falta": fim - agora})
            if fim - timedelta(hours=1) <= agora <= fim and fim - ini > timedelta(hours=3):
                chave = f"{base}|fecha"
                if chave not in enviados:
                    out.append({"chave": chave, "calar": [], "janela": j,
                                "quando": "fecha", "falta": fim - agora})
        elif j["tipo"] in PONTUAIS and ini <= agora <= ini + timedelta(hours=6):
            chave = f"{base}|saiu"
            if chave not in enviados:
                out.append({"chave": chave, "calar": [], "janela": j,
                            "quando": "saiu", "falta": timedelta(0)})
    return out


def _fmt_falta(d: timedelta) -> str:
    s = int(d.total_seconds())
    if s >= 86400:
        return f"{s // 86400} dia(s)"
    if s >= 3600:
        return f"{s // 3600}h{(s % 3600) // 60:02d}"
    return f"{max(1, s // 60)} min"


_DIAS = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")


def fmt_quando(iso: str) -> str:
    d = _dt(iso)
    return f"{_DIAS[d.weekday()]} {d:%d/%m} às {d:%H}h{d:%M}".replace("h00", "h")


def texto_alerta(a: dict) -> tuple[str, str]:
    j = a["janela"]
    acao = (j.get("acao") or "").strip()
    acao = (acao[:1].upper() + acao[1:] + ".") if acao else ""
    if a["quando"] == "antes":
        tit = f"{j['nome']} abre em {_fmt_falta(a['falta'])}"
        txt = f"Abre {fmt_quando(j['inicio'])} e vai até {fmt_quando(j['fim'])}. {acao}"
    elif a["quando"] == "abriu":
        tit = f"{j['nome']} ABERTA"
        txt = f"Vai até {fmt_quando(j['fim'])}. {acao}"
    elif a["quando"] == "fecha":
        tit = f"{j['nome']} fecha em {_fmt_falta(a['falta'])}"
        txt = f"Termina {fmt_quando(j['fim'])}."
    else:
        tit = f"{j['nome']} saiu"
        txt = "Confira em SIGAA > Portal Discente > Meu Plano de Matrículas."
    txt = txt.strip()
    if not j.get("conferido"):
        txt += " (datas ainda não conferidas por você na Config)"
    return tit, txt


# ------------------------------------------------------------- .ics
def ics(periodo: str | None = None) -> str:
    """Prazos em iCalendar (para importar na agenda). Horário de Brasília."""
    def f(iso):
        return _dt(iso).strftime("%Y%m%dT%H%M%S")
    linhas = ["BEGIN:VCALENDAR", "VERSION:2.0",
              "PRODID:-//matricula-bot//calendario UnB//PT", "CALSCALE:GREGORIAN",
              "X-WR-TIMEZONE:America/Sao_Paulo"]
    agora = datetime.now().strftime("%Y%m%dT%H%M%S")
    for j in janelas():
        if periodo and j["periodo"] != periodo:
            continue
        if j["tipo"] in ("aulas", "trancamento_parcial", "trancamento_geral"):
            # janelas longas viram lembrete do último dia
            ini = fim = j["fim"]
            nome = f"Último dia: {j['nome']}"
        else:
            ini, fim, nome = j["inicio"], j["fim"], j["nome"]
        if ini == fim:
            fim = (_dt(fim) + timedelta(minutes=30)).isoformat(timespec="minutes")
        uid = f"{j['periodo']}-{j['tipo']}-{f(j['inicio'])}@matricula-bot"
        linhas += ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{agora}",
                   f"DTSTART;TZID=America/Sao_Paulo:{f(ini)}",
                   f"DTEND;TZID=America/Sao_Paulo:{f(fim)}",
                   f"SUMMARY:UnB — {nome}",
                   f"DESCRIPTION:{j['acao'] or 'calendário oficial da SAA'}"]
        if j["tipo"] in MATRICULA:
            linhas += ["BEGIN:VALARM", "TRIGGER:-PT1H", "ACTION:DISPLAY",
                       f"DESCRIPTION:{nome} abre em 1 hora", "END:VALARM"]
        linhas.append("END:VEVENT")
    linhas.append("END:VCALENDAR")
    return "\r\n".join(linhas) + "\r\n"
