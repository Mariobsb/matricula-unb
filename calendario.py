"""Calendario de matricula 2026.2 (fonte: PDFs oficiais da SAA, ja extraidos).

As datas vem dos calendarios 2026_2_Calend_Mat_Grad e _Ativ_Grad. Quando a SAA
publicar o de 2027.1, basta acrescentar a lista.
"""

from __future__ import annotations

from datetime import datetime

JANELAS = [
    {"nome": "Matrícula (1ª etapa)", "inicio": "2026-07-27T07:00",
     "fim": "2026-07-29T23:59", "acao": "solicitação com processamento"},
    {"nome": "Rematrícula", "inicio": "2026-08-03T07:00",
     "fim": "2026-08-04T23:59", "acao": "solicitação com processamento"},
    {"nome": "Matrícula Extraordinária", "inicio": "2026-08-07T10:00",
     "fim": "2026-08-14T23:59",
     "acao": "vaga direta por ordem de chegada; irreversível"},
    {"nome": "Retirada de disciplina", "inicio": "2026-08-07T10:00",
     "fim": "2026-08-14T23:59",
     "acao": "uma vez por turma; derruba correquisito junto"},
    {"nome": "Trancamento parcial", "inicio": "2026-08-15T00:00",
     "fim": "2026-10-09T23:59", "acao": "por componente"},
    {"nome": "Trancamento geral", "inicio": "2026-08-15T00:00",
     "fim": "2026-11-12T23:59", "acao": "semestre inteiro"},
]


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def situacao(agora: datetime | None = None) -> dict:
    agora = agora or datetime.now()
    abertas, futuras = [], []
    for j in JANELAS:
        ini, fim = _dt(j["inicio"]), _dt(j["fim"])
        item = {**j, "segundos_para_fim": int((fim - agora).total_seconds()),
                "segundos_para_inicio": int((ini - agora).total_seconds())}
        if ini <= agora <= fim:
            abertas.append(item)
        elif agora < ini:
            futuras.append(item)
    futuras.sort(key=lambda x: x["segundos_para_inicio"])
    return {"agora": agora.isoformat(timespec="seconds"),
            "abertas": abertas, "proxima": futuras[0] if futuras else None}
