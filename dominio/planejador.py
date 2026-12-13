"""Planejador de matrícula: monta os melhores ARRANJOS de turmas.

O aluno escolhe as matérias (com peso e, se quiser, "preciso" = tem de entrar),
pode travar uma turma ou excluir turmas, e marca professores para vetar ou
evitar. O motor devolve os K melhores arranjos sem choque — não só "a melhor
grade" — com o motivo de cada matéria que ficou de fora.

Regras duras: sem choque; horário proibido nunca; professor vetado nunca
(a não ser na turma travada); turma travada é a única da matéria; uma matéria
por grupo de equivalência; co-requisito pendente puxa a outra matéria para o
mesmo arranjo; matéria "preciso" sempre entra; CH dentro do máximo.

Pontuação (maior é melhor): a soma dos pesos das matérias domina; depois
menos dias no campus; depois preferência de turno; professor "evitar" pesa
forte (só entra se a matéria não tiver turma melhor).

Puro: sem rede, sem arquivo. Quem busca as turmas e o aluno é o servidor.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from itertools import count

from . import docentes as _doc
from . import horarios

# --------------------------------------------------------------- horários
_DIAS = "234567"
_SLOTS = [("M", s) for s in "12345"] + [("T", s) for s in "123456"] + [("N", s) for s in "1234"]
_IDX = {ts: i for i, ts in enumerate(_SLOTS)}
_POR_DIA = len(_SLOTS)                       # 15
MASCARA_DIA = {d: ((1 << _POR_DIA) - 1) << (i * _POR_DIA) for i, d in enumerate(_DIAS)}
NOME_DIA = horarios.DIAS


def mascara(horario: str) -> int:
    m = 0
    for d, t, s in horarios.blocos(horario):
        m |= 1 << (_DIAS.index(d) * _POR_DIA + _IDX[(t, s)])
    return m


def mascara_regras(regras: list[dict]) -> int:
    m = 0
    for r in regras or []:
        for d in r.get("dias", ""):
            if d in _DIAS:
                for (t, s), i in _IDX.items():
                    if t == r.get("turno"):
                        m |= 1 << (_DIAS.index(d) * _POR_DIA + i)
    return m


def dias_de(m: int) -> list[str]:
    return [d for d in _DIAS if m & MASCARA_DIA[d]]


def _turnos(horario: str) -> dict[str, int]:
    c = {"M": 0, "T": 0, "N": 0}
    for _d, t, _s in horarios.blocos(horario):
        c[t] += 1
    return c


# --------------------------------------------------------------- modelo
@dataclass
class Turma:
    codigo: str
    turma: str
    horario: str = ""
    docentes: list[str] = field(default_factory=list)
    ofertadas: int | None = None
    local: str = ""


@dataclass
class Materia:
    codigo: str
    nome: str = ""
    ch: int = 0
    peso: int = 2                      # 1 (se der) .. 3 (muito)
    preciso: bool = False              # tem de entrar em todo arranjo
    travada: str | None = None         # número da turma travada
    excluidas: set[str] = field(default_factory=set)
    tipo: str = ""                     # obrigatoria | optativa | eletiva
    turmas: list[Turma] = field(default_factory=list)
    consulta_falhou: bool = False      # SIGAA não respondeu (≠ sem oferta)
    bloqueio: str | None = None        # motivo vindo da elegibilidade (pré-req, já cumprida)
    avisos: list[str] = field(default_factory=list)   # condicional, só por equivalência...
    grupo: str | None = None           # grupo de equivalência (mesmo grupo = 1 só)
    coreqs: list[str] = field(default_factory=list)   # co-requisitos ainda pendentes


@dataclass
class Preferencias:
    turnos: dict[str, int] = field(default_factory=dict)   # 'M'|'T'|'N' -> +1 prefiro / -1 evito
    peso_dias: float = 1.0                                  # 0 = não ligo para dias
    ch_max: int | None = None
    ch_min: int | None = None
    professores: dict[str, str] = field(default_factory=dict)   # nome -> vetar|evitar
    proibidos: list[dict] = field(default_factory=list)
    fixos: dict[str, str] = field(default_factory=dict)    # já matriculado: rótulo -> horário
    k: int = 12
    variacoes: int = 3                 # no máx. N arranjos com o mesmo conjunto de matérias
    max_nos: int = 400_000


# pesos da pontuação
P_MATERIA = 1000                       # por ponto de peso da matéria
P_DIA = 100                            # por dia com aula (× peso_dias)
P_EVITAR = 700                         # professor "evitar"
P_TURNO_EVITO = 8                      # por aula (slot) em turno evitado
P_TURNO_PREFIRO = 3                    # por aula em turno preferido


@dataclass
class _Opcao:
    t: Turma
    mask: int
    pts: float                         # turno + evitar
    evitar: str | None
    turnos: dict[str, int]


# --------------------------------------------------------------- triagem
def _opcoes(m: Materia, pref: Preferencias, proib: int) -> tuple[list[_Opcao], str | None, list[str]]:
    """Turmas viáveis da matéria + motivo se nenhuma + avisos de trava."""
    avisos = []
    if m.bloqueio:
        return [], m.bloqueio, avisos
    if not m.turmas:
        if m.consulta_falhou:
            return [], "a consulta de turmas falhou (SIGAA fora?) — tente de novo", avisos
        return [], "sem oferta neste semestre", avisos
    cands = m.turmas
    if m.travada:
        cands = [t for t in m.turmas if t.turma == m.travada]
        if not cands:
            return [], f"a turma travada T{m.travada} não está na oferta", avisos
    motivos = {"excluida": 0, "vetada": 0, "proibida": 0}
    ops = []
    for t in cands:
        if not m.travada and t.turma in m.excluidas:
            motivos["excluida"] += 1
            continue
        niv, quem = _doc.nivel(t.docentes, pref.professores)
        if niv == "vetar" and not m.travada:
            motivos["vetada"] += 1
            continue
        mk = mascara(t.horario)
        if mk & proib:
            motivos["proibida"] += 1
            if m.travada:
                return [], f"a turma travada T{t.turma} cai em horário proibido", avisos
            continue
        if niv == "vetar":
            avisos.append(f"T{t.turma} travada apesar de {quem} estar vetado")
        tn = _turnos(t.horario)
        pts = 0.0
        for k, n in tn.items():
            p = pref.turnos.get(k, 0)
            pts += n * (P_TURNO_PREFIRO if p > 0 else -P_TURNO_EVITO if p < 0 else 0)
        if niv == "evitar":
            pts -= P_EVITAR
        ops.append(_Opcao(t, mk, pts, quem if niv == "evitar" else None, tn))
    if ops:
        return ops, None, avisos
    if motivos["vetada"] and not motivos["proibida"] and not motivos["excluida"]:
        return [], "todas as turmas têm professor vetado", avisos
    if motivos["proibida"] and not motivos["vetada"] and not motivos["excluida"]:
        return [], "todas as turmas caem em horário proibido", avisos
    partes = [f"{n} {k}{'s' if n > 1 else ''}" for k, n in motivos.items() if n]
    return [], "nenhuma turma sobra (" + ", ".join(partes) + ")", avisos


# --------------------------------------------------------------- busca
def montar(materias: list[Materia], pref: Preferencias | None = None) -> dict:
    """Os K melhores arranjos. Nunca lança por dado ruim: diagnostica."""
    pref = pref or Preferencias()
    proib = mascara_regras(pref.proibidos)
    fixo = 0
    for h in pref.fixos.values():
        fixo |= mascara(h)
    erros: list[str] = []
    fora: dict[str, str] = {}
    avisos_mat: dict[str, list[str]] = {m.codigo: list(m.avisos) for m in materias}

    vistos = set()
    viaveis: list[tuple[Materia, list[_Opcao]]] = []
    codigos = {m.codigo for m in materias}
    for m in materias:
        if m.codigo in vistos:
            continue
        vistos.add(m.codigo)
        ops, motivo, av = _opcoes(m, pref, proib)
        avisos_mat[m.codigo] += av
        if fixo and ops:
            livres = [o for o in ops if not (o.mask & fixo)]
            if not livres:
                motivo = "todas as turmas chocam com o que você já tem"
            ops = livres
        falta_co = [c for c in m.coreqs if c not in codigos]
        if ops and falta_co:
            motivo = f"exige {', '.join(falta_co)} no mesmo semestre (co-requisito) — adicione ao plano"
            ops = []
        if not ops:
            fora[m.codigo] = motivo or "sem turma viável"
            continue
        viaveis.append((m, ops))
    # co-requisito sem turma viável derruba quem depende dele (em cadeia)
    mudou = True
    while mudou:
        mudou = False
        for m, _ops in list(viaveis):
            ruins = [c for c in m.coreqs if c in fora]
            if ruins:
                fora[m.codigo] = (f"o co-requisito {', '.join(ruins)} não tem turma viável "
                                  f"({fora[ruins[0]]})")
                viaveis = [(x, o) for x, o in viaveis if x is not m]
                mudou = True
    for m in materias:
        if m.preciso and m.codigo in fora:
            erros.append(f"{m.codigo} está como 'preciso', mas {fora[m.codigo]}")

    # travas que chocam entre si
    trav = [(m, ops[0]) for m, ops in viaveis if m.travada]
    for i in range(len(trav)):
        for j in range(i + 1, len(trav)):
            if trav[i][1].mask & trav[j][1].mask:
                erros.append(f"as turmas travadas {trav[i][0].codigo} T{trav[i][0].travada} e "
                             f"{trav[j][0].codigo} T{trav[j][0].travada} chocam")

    compat = _incompativeis(viaveis)
    res = _buscar(viaveis, pref, fixo, respeitar_preciso=True)
    if not res["arranjos"] and res["truncado"]:
        erros.append("a busca ficou grande demais e parou antes de achar um arranjo — tire "
                     "algumas matérias, trave turmas ou desmarque 'preciso'")
    elif not res["arranjos"] and any(m.preciso for m, _ in viaveis):
        # as "preciso" não cabem juntas: mostra o que dá, sem a exigência
        precisos = [m.codigo for m, _ in viaveis if m.preciso]
        pares = [f"{a} × {b}" for a, b in compat if a in precisos and b in precisos]
        erros.append("as matérias marcadas 'preciso' não cabem juntas"
                     + (f" ({'; '.join(pares)})" if pares else "")
                     + " — mostrando arranjos sem essa exigência")
        res = _buscar(viaveis, pref, fixo, respeitar_preciso=False)

    por_cod = {m.codigo: m for m in materias}
    arranjos = []
    for sc, escolha in res["arranjos"]:
        arranjos.append(_descrever(sc, escolha, viaveis, por_cod, pref, fixo, avisos_mat))
    # quem nunca aparece em arranjo nenhum: por quê?
    em_algum = {c for a in arranjos for c in a["materias"]}
    for m, ops in viaveis:
        if m.codigo not in em_algum and m.codigo not in fora:
            com = [b if a == m.codigo else a for a, b in compat if m.codigo in (a, b)]
            if com:
                fora[m.codigo] = "não cabe junto com " + ", ".join(sorted(com)) + " (choque em todas as turmas)"
            elif pref.ch_max and m.ch > pref.ch_max:
                fora[m.codigo] = f"sozinha já passa da CH máxima ({pref.ch_max}h)"
            else:
                fora[m.codigo] = "entra só em arranjos piores que os mostrados"
    return {"arranjos": arranjos, "fora": fora, "erros": erros,
            "incompativeis": [list(p) for p in compat],
            "truncado": res["truncado"], "nos": res["nos"]}


def _incompativeis(viaveis) -> list[tuple[str, str]]:
    """Pares de matérias que nunca cabem juntas, qualquer que seja a turma."""
    out = []
    for i in range(len(viaveis)):
        for j in range(i + 1, len(viaveis)):
            (a, oa), (b, ob) = viaveis[i], viaveis[j]
            if a.grupo and a.grupo == b.grupo:
                continue                   # equivalentes: não é choque, é "uma ou outra"
            if all(x.mask & y.mask for x in oa for y in ob):
                out.append((a.codigo, b.codigo))
    return out


def _buscar(viaveis, pref: Preferencias, fixo: int, respeitar_preciso: bool) -> dict:
    """Dois níveis: conjuntos de matérias do mais valioso para o menos, e para
    cada conjunto as `variacoes` melhores combinações de turmas.

    O valor otimista de um conjunto (pesos + melhor bônus de turno, sem contar
    dias) decresce na ordem de geração; quando ele não passa do K-ésimo arranjo
    já achado, nenhum conjunto seguinte passaria — a busca para.
    """
    w_dia = P_DIA * max(0.0, pref.peso_dias)
    k, var = max(1, pref.k), max(1, pref.variacoes)
    valor = {m.codigo: m.peso * P_MATERIA + max(0.0, max(o.pts for o in ops))
             for m, ops in viaveis}
    dias_fixo = sum(1 for d in _DIAS if fixo & MASCARA_DIA[d])
    cods_viaveis = {m.codigo for m, _ in viaveis}

    topo: list = []                       # heap mínimo (score, id, escolha)
    contador = count()
    nos = [0]
    truncado = [False]

    def kesimo() -> float:
        return topo[0][0] if len(topo) >= k else float("-inf")

    def valido(conj: list) -> bool:
        if not conj:
            return False
        cods = {m.codigo for m, _ in conj}
        grupos = [m.grupo for m, _ in conj if m.grupo]
        if len(grupos) != len(set(grupos)):
            return False
        if pref.ch_max and sum(m.ch for m, _ in conj) > pref.ch_max:
            return False
        return all(c in cods for m, _ in conj for c in m.coreqs if c in cods_viaveis)

    def variacoes_de(conj: list) -> list:
        """As `var` melhores combinações de turma com TODAS as matérias de conj."""
        ordem = sorted(conj, key=lambda mo: len(mo[1]))
        n = len(ordem)
        melhores: list = []               # heap mínimo (score, id, escolha)
        sel: list = [None] * n

        def piso() -> float:
            loc = melhores[0][0] if len(melhores) >= var else float("-inf")
            return max(loc, kesimo())

        def rec(i: int, mask: int, pts: float):
            nos[0] += 1
            if nos[0] > pref.max_nos:
                truncado[0] = True
                return
            ndias = sum(1 for d in _DIAS if mask & MASCARA_DIA[d])
            if i == n:
                sc = pts - w_dia * ndias
                item = (sc, next(contador), [(ordem[x][0], sel[x]) for x in range(n)])
                if len(melhores) < var:
                    heapq.heappush(melhores, item)
                elif sc > melhores[0][0]:
                    heapq.heapreplace(melhores, item)
                return
            resto = 0.0                     # checagem antecipada + teto
            for m, ops in ordem[i:]:
                b = None
                for o in ops:
                    if not (o.mask & mask) and (b is None or o.pts > b):
                        b = o.pts
                if b is None:
                    return                  # alguma matéria já não cabe: beco
                resto += m.peso * P_MATERIA + max(0.0, b)
            if pts + resto - w_dia * ndias <= piso():
                return
            m, ops = ordem[i]
            for o in sorted(ops, key=lambda x: -x.pts):
                if o.mask & mask:
                    continue
                sel[i] = o
                rec(i + 1, mask | o.mask, pts + m.peso * P_MATERIA + o.pts)
                if truncado[0]:
                    return
            sel[i] = None

        rec(0, fixo, 0.0)
        return melhores

    # Conjuntos do mais valioso para o menos, por busca "melhor primeiro" na
    # árvore inclui/exclui. Só nascem conjuntos que respeitam o teto de CH, um
    # por grupo de equivalência, as "preciso" e a compatibilidade par a par
    # (alguma turma de cada sem choque) — assim um teto de CH baixo ou muitos
    # choques não gastam o orçamento com conjuntos que nunca dariam arranjo.
    # O teto de um nó é o valor das incluídas + mochila fracionária das que
    # ainda cabem (admissível): um conjunto completo sai com o valor exato,
    # então eles saem em ordem decrescente de valor.
    n = len(viaveis)
    ordem_m = sorted(range(n), key=lambda i: -valor[viaveis[i][0].codigo])
    mats = [viaveis[i] for i in ordem_m]
    vals = [valor[m.codigo] for m, _ in mats]
    chs = [max(0, m.ch or 0) for m, _ in mats]
    forcar = [respeitar_preciso and m.preciso for m, _ in mats]
    livres = [[o for o in ops if not (o.mask & fixo)] for _m, ops in mats]

    def dbits(mask: int) -> int:
        return sum(1 << j for j, d in enumerate(_DIAS) if mask & MASCARA_DIA[d])

    fixo_d = dbits(fixo)
    certos = []                             # dias que a matéria usa em QUALQUER turma
    for ops in livres:
        b = (1 << len(_DIAS)) - 1
        for o in ops:
            b &= dbits(o.mask)
        certos.append(b if ops else 0)
    choca = [0] * n                         # bits das matérias sem nenhum par sem choque
    for a in range(n):
        for b2 in range(a + 1, n):
            if not any(not (x.mask & y.mask) for x in livres[a] for y in livres[b2]):
                choca[a] |= 1 << b2
                choca[b2] |= 1 << a
    gid = {g: j for j, g in enumerate(sorted({m.grupo for m, _ in mats if m.grupo}))}
    gbit = [(1 << gid[m.grupo]) if m.grupo else 0 for m, _ in mats]
    cap = pref.ch_max if pref.ch_max else None
    dens = sorted(range(n), key=lambda a: -(vals[a] / max(chs[a], 1)))
    # 2ª mochila: horários. Cada matéria ocupa pelo menos `smin` horários (a
    # turma mais curta) e todas cabem só nos horários livres que existem.
    uni = 0
    for ops in livres:
        for o in ops:
            uni |= o.mask
    vagas_h = bin(uni & ~fixo).count("1")
    smin = [min((bin(o.mask).count("1") for o in ops), default=0) for ops in livres]
    dens_h = sorted(range(n), key=lambda a: -(vals[a] / max(smin[a], 1)))
    forc_idx = [a for a in range(n) if forcar[a]]

    def mochila(ordem_d: list, pesos: list, resto, i: int, inc: int, gs: int) -> float:
        extra = 0.0
        for a in ordem_d:
            if a < i or not livres[a] or (choca[a] & inc) or (gbit[a] & gs):
                continue
            if resto is None or pesos[a] <= resto:
                extra += vals[a]
                if resto is not None:
                    resto -= pesos[a]
            elif resto > 0:
                extra += vals[a] * resto / pesos[a]
                break
            else:
                break
        return extra

    def teto(i: int, inc: int, val: float, ch: int, gs: int) -> float:
        """Valor das incluídas + o mínimo de duas mochilas fracionárias (CH e
        horários) — as duas são otimistas, então o mínimo também é."""
        usados = sum(smin[a] for a in range(n) if inc >> a & 1)
        e_ch = mochila(dens, chs, None if cap is None else cap - ch, i, inc, gs)
        e_h = mochila(dens_h, smin, max(0, vagas_h - usados), i, inc, gs)
        return val + min(e_ch, e_h)

    def ainda_cabem_forcadas(i: int, inc: int, ch: int, gs: int) -> bool:
        falta_ch = 0
        for a in forc_idx:
            if a < i:
                continue
            if not livres[a] or (choca[a] & inc) or (gbit[a] & gs):
                return False
            falta_ch += chs[a]
        return cap is None or ch + falta_ch <= cap

    # Corte de viabilidade: cada nó leva uma "testemunha" (máscara de uma escolha
    # de turmas sem choque para as incluídas). Incluir uma matéria primeiro tenta
    # estender a testemunha; só se não der, procura outra (DFS com verificação
    # antecipada). Conjunto PROVADO sem arranjo corta a subárvore inteira.
    # Orçamento próprio: se acabar, a resposta é "não sei" e nada é cortado
    # (correto, só mais lento) — sem marcar truncado.
    IMPOSSIVEL = -1
    orc = [max(5000, pref.max_nos // 2)]

    def testemunha(inc: int):
        if orc[0] <= 0:
            return None
        idx = [a for a in range(n) if inc >> a & 1]
        ini = min(5000, orc[0])
        passos = [ini]

        def dfs(resto: list, mask: int):
            if not resto:
                return mask
            passos[0] -= 1
            if passos[0] <= 0:
                return None
            opc = {a: [o for o in livres[a] if not (o.mask & mask)] for a in resto}
            a = min(resto, key=lambda x: len(opc[x]))     # a mais restrita primeiro
            if not opc[a]:
                return IMPOSSIVEL
            outros = [x for x in resto if x != a]
            incerto = False
            for o in opc[a]:
                m2 = mask | o.mask
                if any(all(p.mask & m2 for p in opc[x]) for x in outros):
                    continue                # verificação antecipada
                r = dfs(outros, m2)
                if r is None:
                    incerto = True
                elif r != IMPOSSIVEL:
                    return r
            return None if incerto else IMPOSSIVEL

        r = dfs(idx, fixo)
        orc[0] -= ini - max(0, passos[0])
        return r

    # nó: (-teto, -profundidade, id, i, inc, val, ch, grupos, dias certos, testemunha)
    fila = [(-teto(0, 0, 0.0, 0, 0), 0, 0, 0, 0, 0.0, 0, 0, 0, fixo)]
    vistos = 0
    limite_nos = max(1000, pref.max_nos // 2)
    while fila:
        neg, _p, _c, i, inc, val, ch, gs, dias, wit = heapq.heappop(fila)
        if -neg - w_dia * dias_fixo <= kesimo():
            break                           # nada daqui para baixo entra no top-K
        vistos += 1
        if vistos > limite_nos:
            truncado[0] = True
            break
        nd = bin(dias | fixo_d).count("1")
        if -neg - w_dia * nd <= kesimo():
            continue                        # este ramo já não alcança o K-ésimo
        if i == n:
            conj = [mats[a] for a in range(n) if inc >> a & 1]
            if not valido(conj):
                continue
            for item in variacoes_de(conj):
                heapq.heappush(topo, item)
                if len(topo) > k:
                    heapq.heappop(topo)
            if truncado[0]:
                break
            continue
        filhos = []
        if livres[i] and not (choca[i] & inc) and not (gbit[i] & gs) \
                and (cap is None or ch + chs[i] <= cap):
            inc2 = inc | 1 << i
            w2 = None
            if wit is not None:             # estende a testemunha, se der
                o = next((o for o in livres[i] if not (o.mask & wit)), None)
                if o is not None:
                    w2 = wit | o.mask
            if w2 is None:
                w2 = testemunha(inc2)       # None = não sei (segue sem cortar)
            if w2 != IMPOSSIVEL:
                filhos.append((inc2, val + vals[i], ch + chs[i], gs | gbit[i], dias | certos[i], w2))
        if not forcar[i]:
            filhos.append((inc, val, ch, gs, dias, wit))
        for inc2, val2, ch2, gs2, dias2, w2 in filhos:
            if not ainda_cabem_forcadas(i + 1, inc2, ch2, gs2):
                continue
            heapq.heappush(fila, (-teto(i + 1, inc2, val2, ch2, gs2), -(i + 1), next(contador),
                                  i + 1, inc2, val2, ch2, gs2, dias2, w2))
    arranjos = [(sc, esc) for sc, _i, esc in sorted(topo, key=lambda x: (-x[0], x[1]))]
    if truncado[0] and len(arranjos) < k:
        # a busca exata parou no limite: completa com arranjos gulosos (cabem de
        # verdade, mas podem não ser os melhores — a tela avisa que truncou)
        tem = {frozenset(m.codigo for m, _ in e) for _s, e in arranjos}
        for sc, esc in _gulosos(viaveis, pref, fixo, respeitar_preciso, cods_viaveis):
            chave = frozenset(m.codigo for m, _ in esc)
            if chave not in tem and len(arranjos) < k:
                tem.add(chave)
                arranjos.append((sc, esc))
        arranjos.sort(key=lambda x: -x[0])
    return {"arranjos": arranjos, "truncado": truncado[0], "nos": nos[0]}


def _gulosos(viaveis, pref: Preferencias, fixo: int, respeitar_preciso: bool,
             cods_viaveis: set) -> list:
    """Arranjos gulosos (um por ordem de tentativa, conjuntos distintos): põe as
    matérias pela ordem — 'preciso' e mais pesadas primeiro — na turma que cabe
    e menos aumenta os dias. Só para quando a busca exata trunca."""
    w_dia = P_DIA * max(0.0, pref.peso_dias)

    def ndias(mask: int) -> int:
        return sum(1 for d in _DIAS if mask & MASCARA_DIA[d])

    base = sorted(range(len(viaveis)),
                  key=lambda i: (not (respeitar_preciso and viaveis[i][0].preciso), -viaveis[i][0].peso))
    vistos, out = set(), []
    for t in range(-1, len(base)):
        ordem = base if t < 0 else base[:t] + base[t + 1:] + [base[t]]
        mask, ch, grupos, esc = fixo, 0, set(), []
        for i in ordem:
            m, ops = viaveis[i]
            if (m.grupo and m.grupo in grupos) or (pref.ch_max and ch + (m.ch or 0) > pref.ch_max):
                continue
            melhor = None
            for o in ops:
                if o.mask & mask:
                    continue
                v = o.pts - w_dia * (ndias(mask | o.mask) - ndias(mask))
                if melhor is None or v > melhor[0]:
                    melhor = (v, o)
            if melhor is None:
                continue
            esc.append((m, melhor[1]))
            mask |= melhor[1].mask
            ch += m.ch or 0
            if m.grupo:
                grupos.add(m.grupo)
        while True:                         # co-requisito sem o par: sai
            cods = {m.codigo for m, _ in esc}
            novo = [(m, o) for m, o in esc if all(c in cods for c in m.coreqs if c in cods_viaveis)]
            if len(novo) == len(esc):
                break
            esc = novo
        cods = {m.codigo for m, _ in esc}
        if not esc or (respeitar_preciso and any(m.preciso and m.codigo not in cods for m, _ in viaveis)):
            continue
        if frozenset(cods) in vistos:
            continue
        vistos.add(frozenset(cods))
        mk = fixo
        for _m, o in esc:
            mk |= o.mask
        out.append((sum(m.peso * P_MATERIA + o.pts for m, o in esc) - w_dia * ndias(mk), esc))
    out.sort(key=lambda x: -x[0])
    return out


# --------------------------------------------------------------- saída
def _descrever(sc, escolha, viaveis, por_cod, pref: Preferencias, fixo: int,
               avisos_mat: dict[str, list[str]]) -> dict:
    ops_de = {m.codigo: ops for m, ops in viaveis}
    mask_tot = fixo
    for _m, o in escolha:
        mask_tot |= o.mask
    turmas, avisos = [], []
    ch = 0
    turnos = {"M": 0, "T": 0, "N": 0}
    pontos = {"materias": 0.0, "dias": 0.0, "turno": 0.0, "evitar": 0.0}
    for m, o in sorted(escolha, key=lambda mo: mo[0].codigo):
        ch += m.ch
        for k2, v in o.turnos.items():
            turnos[k2] += v
        pontos["materias"] += m.peso * P_MATERIA
        if o.evitar:
            pontos["evitar"] -= P_EVITAR
            avisos.append(f"{m.codigo} T{o.t.turma}: {o.evitar} (marcado para evitar) — "
                          f"não há turma melhor que caiba")
        pontos["turno"] += o.pts + (P_EVITAR if o.evitar else 0)
        if not horarios.blocos(o.t.horario):
            avisos.append(f"{m.codigo} T{o.t.turma}: sem horário definido no SIGAA — "
                          f"não dá para checar choque")
        for a in avisos_mat.get(m.codigo, []):
            avisos.append(f"{m.codigo}: {a}")
        # reservas: outras turmas da mesma matéria que cabem no resto do arranjo
        resto = mask_tot & ~o.mask
        reservas = []
        if not m.travada:
            for o2 in sorted(ops_de.get(m.codigo, []), key=lambda x: -x.pts):
                if o2 is o or (o2.mask & resto):
                    continue
                reservas.append({"turma": o2.t.turma, "horario": o2.t.horario,
                                 "humano": horarios.humano(o2.t.horario),
                                 "docentes": o2.t.docentes, "evitar": o2.evitar})
        turmas.append({"codigo": m.codigo, "nome": m.nome, "turma": o.t.turma,
                       "horario": o.t.horario, "humano": horarios.humano(o.t.horario),
                       "docentes": o.t.docentes, "ofertadas": o.t.ofertadas,
                       "local": o.t.local, "ch": m.ch, "tipo": m.tipo,
                       "travada": bool(m.travada), "evitar": o.evitar,
                       "reservas": reservas})
    dias = dias_de(mask_tot)
    pontos["dias"] = -P_DIA * max(0.0, pref.peso_dias) * len(dias)
    aulas_dia = {NOME_DIA[d]: bin(mask_tot & MASCARA_DIA[d]).count("1") for d in dias}
    if pref.ch_min and ch < pref.ch_min:
        avisos.append(f"CH {ch}h abaixo do mínimo de {pref.ch_min}h por semestre")
    codigos = {m.codigo for m, _ in escolha}
    return {"score": round(sc, 1), "materias": sorted(codigos), "turmas": turmas,
            "dias": [NOME_DIA[d] for d in dias], "n_dias": len(dias),
            "aulas_por_dia": aulas_dia, "turnos": turnos, "ch": ch,
            "pontos": {k2: round(v, 1) for k2, v in pontos.items()},
            "avisos": avisos,
            "sem": sorted(c for c in por_cod if c not in codigos)}
