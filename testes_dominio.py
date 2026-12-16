"""Testes da Fase 0 contra casos REAIS ja verificados no SIGAA."""

import sys

from dominio import expressoes, horarios
from dominio.elegibilidade import Aluno, carregar_curriculo

falhas = []


def caso(nome, cond, extra=""):
    print(f"  {'PASSA' if cond else 'FALHA'}  {nome} {extra}")
    if not cond:
        falhas.append(nome)


print("== horarios")
caso("24T45 vira Seg/Qua 16:00-17:50",
     horarios.humano("24T45") == "Seg/Qua 16:00-17:50")
caso("46T23 x 24T23 chocam (quarta 14h)", horarios.chocam("46T23", "24T23"))
caso("24M12 x 24M34 nao chocam", not horarios.chocam("24M12", "24M34"))
caso("35T23 e proibido ter/qui tarde",
     horarios.proibido("35T23", [{"dias": "35", "turno": "T", "rotulo": "x"}]) == "x")
caso("6M12 nao e proibido",
     horarios.proibido("6M12", [{"dias": "35", "turno": "T", "rotulo": "x"}]) is None)

print("== expressoes (fichas reais)")
r = expressoes.analisar("( ( IFD0171 E MAT0027 E MAT0031 ) )",
                        {"IFD0171", "MAT0027", "MAT0031"})
caso("ENM0121: E puro cumprido", r["ok"] and r["parse_ok"])
r = expressoes.analisar("( ENM0163 OU ENM0120 OU ENM0203 )", {"ENM0120"})
caso("ENM0164: OU com um ramo cumprido -> ok", r["ok"])
r = expressoes.analisar("( ENM0163 OU ENM0120 OU ENM0203 )", {"MAT0025"})
caso("ENM0164: OU sem nenhum ramo -> falta", not r["ok"] and "ENM0120" in r["faltam"])
r = expressoes.analisar("( ( IQD0058 ) OU ( CEL0054 ) )", {"IQD0058"})
caso("IQD0004 (cerveja): OU cumprido via equivalencia", r["ok"])
r = expressoes.analisar("( CEL0089 ) E ( CEL0082 )", {"CEL0089"})
caso("ICB0298: E parcial -> falta CEL0082", not r["ok"] and r["faltam"] == ["CEL0082"])
r = expressoes.analisar("-", {"X"})
caso("'-' = sem exigencia", r["ok"])
r = expressoes.analisar("( ( VIS0220 ) OU ( VIS0173 ) OU ( VIS0143 ) OU ( VIS0165", set())
caso("texto truncado nao explode (fallback)", not r["ok"])

print("== elegibilidade (dados reais do Mario)")
a = Aluno()
caso("IQD0058 cumprida por equivalencia de IQD0125", "IQD0058" in a.cumpridas)
# (12/12/2026: ENM0121 saiu da matricula; o caso de equivalencia agora usa a
#  CIC0229, ainda cursando, e a grade e checada contra o cursando sincronizado)
caso("CIC0228 conta como cursando (equivalencia da CIC0229)",
     a.status("CIC0228") == "cursando (equivalencia)", str(a.status("CIC0228")))
caso("grade bate com o cursando sincronizado", len(a.grade) == len(a.cursando) > 0,
     f"{len(a.grade)} x {len(a.cursando)}")
# (15/12/2026: ENE0068 fechou 2026.2 e saiu do cursando; o choque agora e
#  checado contra a CIC0229, 24M34, que segue em curso)
v = a.avaliar_alvo("ENM0120", horario="24M34")
caso("Mecanica 1 recusada por choque com Circuitos Logicos (24M34)",
     not v["ok"] and any("CIC0229" in p for p in v["problemas"]), str(v["problemas"]))
v = a.avaliar_alvo("EPR0064", horario="24N12",
                   expressao_pre="( ( EST0023 ) )")
caso("EPR0064 aprovada (pre-req EST0023 + noite livre)", v["ok"], str(v["problemas"]))
v = a.avaliar_alvo("CIC0099", expressao_pre="( CIC0229 E CIC0231 )")
caso("CIC0099 recusada (pre-reqs ainda cursando, nao aprovados)", not v["ok"])
v = a.avaliar_alvo("ENM0128", horario="35N12")
caso("ENM0128 T02 voltaria sem conflito", v["ok"], str(v["problemas"]))
ok_co, pend = a.corequisito_satisfeito("CIC0231")
caso("correquisito do Lab satisfeito (CIC0229 cursando)", ok_co)

cur = carregar_curriculo()
caso("curriculo com 56 componentes", len(cur) == 56)
caso("curriculo tem nivel/semestre", all("level" in c for c in cur))

print("== integralizacao (regra do SIGAA)")
import json as _json, pathlib as _pl  # noqa: E401
import integralizacao as ig
g_t = {"requisitos": {"total_minima": 300, "obrig_total": 200, "optativa_minima": 100,
                      "complementar_minima": 0, "eletivos_max": 60},
       "nodes": [{"id": "OBR0001", "tipo": "obrigatoria", "level": 1, "hours": 120},
                 {"id": "OBR0002", "tipo": "obrigatoria", "level": 2, "hours": 80},
                 {"id": "OPT0001", "tipo": "optativa", "level": 0, "hours": 60},
                 {"id": "OPT0002", "tipo": "optativa", "level": 0, "hours": 60}]}
al_t = {"aprovadas": ["OBR0001", "OPT0001", "LIV0001"],
        "equivalencias": {"EQV0001": ["OPT0002"]},
        "aproveitamentos": [{"codigo": "EQV0001", "ch": 60, "status": "previsto"}],
        "cursando": {"OBR0002": {}}}
r = ig.calcular(al_t, g_t, ch_eletivas={"LIV0001": 90})
caso("eletiva conta ate o teto (60) e optativa ate o minimo (100)",
     r["integralizado"] == 220, str(r["integralizado"]))
r = ig.calcular(al_t, g_t, incluir_previstos=True, ch_eletivas={"LIV0001": 90})
caso("aproveitamento previsto (por equivalencia) so entra na projecao",
     r["cumprido"]["optativa"] == 120 and
     ig.calcular(al_t, g_t, ch_eletivas={"LIV0001": 90})["cumprido"]["optativa"] == 60)
r = ig.calcular(al_t, g_t, incluir_previstos=True, incluir_cursando=True,
                ch_eletivas={"LIV0001": 90})
caso("projecao com cursando fecha 300/300 = 100%",
     r["integralizado"] == 300 and r["percentual"] == 100.0, str(r["integralizado"]))
caso("equivalentes contam uma vez so",
     ig.calcular({"aprovadas": ["OPT0002", "EQV0001"],
                  "equivalencias": {"EQV0001": ["OPT0002"]}}, g_t)["cumprido"]["optativa"] == 60)
caso("aproveitamento indeferido nunca conta",
     ig.calcular({"aproveitamentos": [{"codigo": "OPT0001", "status": "indeferido"}]},
                 g_t, incluir_previstos=True)["integralizado"] == 0)
caso("concluidas inclui equivalente do aproveitamento",
     "OPT0002" in ig.concluidas({"aproveitamentos": [{"codigo": "EQV0001",
                                 "equivale_a": "OPT0002"}]}))
caso("eletiva repetida (aprovada + aproveitamento) conta uma vez so",
     ig.calcular({"aprovadas": ["LIV0001"],
                  "aproveitamentos": [{"codigo": "LIV0001", "ch": 30, "status": "deferido"}]},
                 g_t, ch_eletivas={"LIV0001": 30})["cumprido"]["eletiva"] == 30)
r = ig.calcular({"aprovadas": ["LIV0009"]}, g_t)
caso("eletiva sem CH conta 0h e e devolvida em eletivas_sem_ch",
     r["cumprido"]["eletiva"] == 0 and r["eletivas_sem_ch"] == ["LIV0009"])
caso("aproveitamentos malformados sao ignorados, sem excecao",
     ig.calcular({"aproveitamentos": [1, None, {"codigo": ""}, "x",
                                      {"codigo": "OPT0001", "ch": "60h", "status": "DEFERIDO"}]},
                 g_t)["integralizado"] == 60
     and ig.concluidas({"aproveitamentos": "lixo", "aprovadas": "OBR0001"}) == [])
caso("previstas = so o que depende de aproveitamento nao deferido",
     sorted(ig.previstas(al_t)) == ["EQV0001", "OPT0002"])
caso("grupos de equivalencia fecham transitivamente",
     ig.grupos_equivalencia({"equivalencias": {"A": ["B"], "C": ["B"]}}) == [["A", "B", "C"]])
caso("requisitos que fecham => % oficial; que nao fecham => estimativa",
     ig.cenarios({}, g_t)["estimativa"] is False
     and ig.cenarios({}, {**g_t, "requisitos": {**g_t["requisitos"], "total_minima": 400}})["estimativa"]
     and ig.cenarios({}, {"nodes": g_t["nodes"]})["estimativa"])

print("== grafos de curso (scraper offline)")
import curriculo_scraper as cs
caso("slug valida so [a-z0-9-] (bloqueia path traversal)",
     cs.slug_valido("engenharia-quimica") and not cs.slug_valido("../dados_aluno")
     and not cs.slug_valido("a/b") and not cs.slug_valido("") and cs.carregar_grafo("..\\x") is None)
_orig = cs.prereq.consultar
try:
    cs.prereq.consultar = lambda c: None            # SIGAA fora do ar
    _cache = {}
    caso("consulta de pre-requisito que falha NAO vai para o cache",
         cs._pre_de("ABC0001", _cache) is None and "ABC0001" not in _cache)
    cs.prereq.consultar = lambda c: {"pre": ""}     # ficha diz: sem pre-requisito
    caso("'sem pre-requisito' confirmado fica no cache como '-'",
         cs._pre_de("ABC0001", _cache) == "-" and _cache["ABC0001"] == "-")
finally:
    cs.prereq.consultar = _orig
caso("no com consulta falha fica marcado como nao verificado",
     cs._prereq_do_no(None, {"X"}, "Y") == {"prereq": [], "prereq_expr": None,
                                            "prereq_verificado": False}
     and cs._prereq_do_no("(ABC0001 OU XYZ0002) E ABC0003", {"ABC0001", "ABC0003"}, "Q")["prereq"]
     == ["ABC0001", "ABC0003"])

_gp = _pl.Path("dados/grafos/mecatronica.json")
if _gp.exists():   # dados reais (local): historico oficial de 07/08/2026 (1245h = 31,92%)
    # + ENE0066 (30h) APROVADA em 2026.2, lida no Relatorio de Notas em 15/12/2026
    c = ig.cenarios(a.dados, _json.loads(_gp.read_text(encoding="utf-8")))
    caso("historico oficial + ENE0066 aprovada em 2026.2: 1275/3900h = 32,69%",
         c["hoje"]["integralizado"] == 1275 and c["hoje"]["percentual"] == 32.69, str(c["hoje"]))
    caso("+ Introducao ao Direito 1 (FDD0006 -> FDD0155): 1335h = 34,23%",
         c["com_previstos"]["integralizado"] == 1335
         and c["com_previstos"]["percentual"] == 34.23, str(c["com_previstos"]))

print("== periodo das turmas (sem rede)")
import turmas as tm   # noqa: E402

caso("ler '2027.1'", tm.ler_periodo("2027.1") == (2027, 1))
caso("rejeita lixo e periodo 5", tm.ler_periodo("2027.5") is None and tm.ler_periodo("x") is None)
caso("proximo de 2026.2 e 2027.1", tm.proximo_regular(2026, 2) == (2027, 1))
caso("proximo de 2027.1 e 2027.2", tm.proximo_regular(2027, 1) == (2027, 2))
caso("ferias 2026.4 -> 2027.1", tm.proximo_regular(2026, 4) == (2027, 1))
caso("tarefa antiga (sem campo) fica em 2026.2",
     tm.periodo_da_tarefa({"codigo": "ENM0203"}) == (2026, 2))
caso("tarefa nova guarda o proprio periodo",
     tm.periodo_da_tarefa({"periodo": "2027.1"}) == (2027, 1))
_orig_vig, _orig_of, _orig_pref = tm.periodo_vigente, tm.oferta_publicada, tm.preferencia_periodo
try:
    tm.periodo_vigente = lambda: (2026, 2)
    tm.preferencia_periodo = lambda: "auto"
    tm.oferta_publicada = lambda a, p: (a, p) == (2027, 1)
    caso("auto: oferta de 2027.1 publicada -> alvo 2027.1", tm.periodo_alvo() == (2027, 1))
    tm.oferta_publicada = lambda a, p: False
    caso("auto: proximo sem oferta -> fica no vigente", tm.periodo_alvo() == (2026, 2))
    tm.preferencia_periodo = lambda: "2026.2"
    tm.oferta_publicada = lambda a, p: True
    caso("Config fixa 2026.2 vence o automatico", tm.periodo_alvo() == (2026, 2))
finally:
    tm.periodo_vigente, tm.oferta_publicada, tm.preferencia_periodo = _orig_vig, _orig_of, _orig_pref

if a.grade:
    _h = next(iter(a.grade.values()))
    _h = _h if isinstance(_h, str) else str(_h)
    caso("mesmo semestre: horario da propria grade choca", a.checar_horario(_h) is not None, _h)
    caso("outro semestre: grade atual nao conta como choque",
         a.checar_horario(_h, outro_semestre=True) in (None,) or
         str(a.checar_horario(_h, outro_semestre=True)).startswith("horário proibido"))

caso("'Nao foram encontrados' (entidade HTML) = vazio legitimo",
     bool(tm._SEM_RESULTADO.search("<li>N&#227;o foram encontrados resultados para a busca</li>")))
caso("pagina sem tabela e sem a frase = falha silenciosa (repete)",
     not tm._SEM_RESULTADO.search("<html><body>SIGAA - home publica</body></html>"))

caso("periodo nao-texto (numero vindo do WS) -> None, sem excecao",
     tm.ler_periodo(2027.1) is None and tm.ler_periodo(None) is None)
caso("periodo gravado no detalhe (o que vai pro banco) sobrevive ao restart",
     tm.periodo_da_tarefa({"detalhe": {"periodo": "2027.1"}}) == (2027, 1))

print("== cache de periodo: falha nao repete rede por 1 min; vigente cai no disco")
import tempfile, pathlib as _pl   # noqa: E402,E401
_chamadas = []
tm._cache_per.pop("teste", None)
tm._guardado("teste", lambda: _chamadas.append(1))      # devolve None (falha)
tm._guardado("teste", lambda: _chamadas.append(1))
caso("falha guardada: 2a chamada nao vai a rede", len(_chamadas) == 1)
tm._cache_per.pop("teste", None)
_sv_vig = (tm._ler_vigente_sigaa, tm._VIGENTE_LIDO, dict(tm._cache_per))
try:
    _tmpd = _pl.Path(tempfile.mkdtemp())
    tm._VIGENTE_LIDO = _tmpd / "periodo_vigente.json"
    tm._cache_per.pop("vigente", None); tm._cache_per.pop("vigente_falha", None)
    tm._ler_vigente_sigaa = lambda timeout: None
    caso("nunca confirmado e SIGAA fora -> None (nao estima)", tm.periodo_vigente_confirmado() is None)
    tm._cache_per.pop("vigente_falha", None)
    tm._ler_vigente_sigaa = lambda timeout: (2026, 2)
    caso("leitura boa e gravada", tm.periodo_vigente_confirmado() == (2026, 2)
         and tm._VIGENTE_LIDO.exists())
    tm._cache_per.pop("vigente", None); tm._cache_per.pop("vigente_falha", None)
    tm._ler_vigente_sigaa = lambda timeout: None
    caso("SIGAA fora depois: vale a ultima confirmada (disco)",
         tm.periodo_vigente_confirmado() == (2026, 2))
finally:
    tm._ler_vigente_sigaa, tm._VIGENTE_LIDO = _sv_vig[0], _sv_vig[1]
    tm._cache_per.clear(); tm._cache_per.update(_sv_vig[2])

print("== regra de semestre para AGIR (sem rede, sem banco, sem navegador)")
import asyncio as _aio   # noqa: E402
import credenciais as _cr   # noqa: E402
import orquestrador as _oq   # noqa: E402
import persistencia as _ps   # noqa: E402
_sv_o = (_ps.salvar_tarefa, _ps.evento, tm.periodo_vigente_confirmado,
         tm.oferta_publicada, tm.preferencia_periodo, _cr.obter, _cr.perfil_navegador)
try:
    _ps.salvar_tarefa = lambda t: None
    _ps.evento = lambda tid, niv, msg: {"ts": "", "tarefa_id": tid, "nivel": niv, "msg": msg}
    _cr.obter = lambda c: {}
    _cr.perfil_navegador = lambda c: _pl.Path(tempfile.gettempdir()) / "perfil-teste"
    tm.preferencia_periodo = lambda: "auto"
    tm.oferta_publicada = lambda ano, p: True
    _vig_teste = [(2026, 2)]
    tm.periodo_vigente_confirmado = lambda *x, **k: _vig_teste[0]

    async def _emite(m):
        pass

    def _orq():
        o = _oq.Orquestrador.__new__(_oq.Orquestrador)   # sem credenciais reais
        o._emitir, o.conta, o.aluno, o.tarefas = _emite, "teste", a, {}
        o._fila, o._resolvidos, o._claims, o.saude = _aio.Queue(), set(), {}, {}
        o._wids_vivos, o.n_atuadores, o._rodando = set(), 1, True
        o._breaker_ate, o._falhas_login, o._LIM_FALHAS, o._COOLDOWN = 0.0, 0, 3, 120
        o._loop = None
        o._executar_sync = lambda *x, **k: {"resultado": "CHEGOU_AO_NAVEGADOR"}
        return o

    def _cria(d):
        async def f():
            return await _orq().criar_tarefa(d)
        return _aio.run(f())

    t = _cria({"modo": "agora", "codigo": "ENE0304", "turmas": ["01"], "periodo": "2027.1"})
    caso("matricular AGORA turma de 2027.1 (vigente 2026.2) -> recusada",
         t["estado"] == "recusada" and "2027.1" in t["detalhe"].get("motivo", ""), str(t["detalhe"]))
    t = _cria({"modo": "ensaio", "codigo": "ENE0304", "turmas": ["01"], "periodo": "2027.1"})
    caso("ensaio de 2027.1 -> recusado", t["estado"] == "recusada")
    t = _cria({"modo": "trocar", "codigo": "ENE0304", "turmas": ["01"], "periodo": "2027.1",
               "larga_codigo": "ENE0068", "larga_turma": "02"})
    caso("troca para turma de 2027.1 -> recusada (nao larga nada)", t["estado"] == "recusada")
    t = _cria({"modo": "matricular", "codigo": "ENE0304", "turmas": ["01"], "periodo": "2027.1"})
    caso("monitorar-e-matricular em 2027.1 -> vigia, com aviso de que so avisa por ora",
         t["estado"] == "vigiando" and any("só aviso" in x for x in t["detalhe"].get("avisos", [])),
         str(t["detalhe"]))
    caso("periodo vai para o detalhe (persistido)", t["detalhe"].get("periodo") == "2027.1")
    t = _cria({"modo": "avisar", "codigo": "ENE0304", "turmas": ["01"], "periodo": "2027.1"})
    caso("avisar em 2027.1 -> vigia normalmente", t["estado"] == "vigiando")
    t = _cria({"modo": "largar", "codigo": "ENE0068", "turmas": ["02"], "periodo": "2027.1"})
    caso("remover usa SEMPRE o vigente (ignora o periodo pedido)", t["periodo"] == "2026.2")
    _vig_teste[0] = None
    t = _cria({"modo": "agora", "codigo": "ENE0304", "turmas": ["01"], "periodo": "2026.2"})
    caso("vigente nao confirmado -> matricular agora recusado (falha fechada)",
         t["estado"] == "recusada" and "confirmar" in t["detalhe"].get("motivo", ""))

    def _atuador(t, vig):
        _vig_teste[0] = vig

        async def f():
            o = _orq()
            o.tarefas[t["id"]] = t
            await o._fila.put(t["id"])
            wk = _aio.create_task(o._worker_atuador(0))
            for _ in range(100):                      # até 5 s
                await _aio.sleep(0.05)
                if t["estado"] not in ("na_fila", "executando"):
                    break
            wk.cancel()
            return t
        return _aio.run(f())

    def _tarefa(tipo, per):
        return {"id": "t-" + tipo + per, "tipo": tipo, "codigo": "ENE0304", "turmas": ["01"],
                "conta": "teste", "depto": "443", "estado": "na_fila", "de_verdade": True,
                "auto": tipo == "vigiar", "periodo": per,
                "detalhe": {"conta": "teste", "periodo": per}}

    t = _atuador(_tarefa("vigiar", "2027.1"), (2026, 2))
    caso("atuador: auto de 2027.1 NAO chega ao navegador e volta a alerta",
         t["detalhe"].get("ultimo_resultado") is None and t["estado"] == "alerta"
         and t["de_verdade"] is False, str(t))
    t = _atuador(_tarefa("matricular", "2027.1"), (2026, 2))
    caso("atuador: matricular de 2027.1 -> falha sem navegador",
         t["detalhe"].get("ultimo_resultado") is None and t["estado"] == "falha", str(t))
    t = _atuador(_tarefa("matricular", "2026.2"), None)
    caso("atuador: vigente nao confirmado -> nao age",
         t["detalhe"].get("ultimo_resultado") is None and t["estado"] == "falha"
         and "confirmar" in t["detalhe"].get("motivo", ""), str(t))
    t = _atuador(_tarefa("trocar", "2027.1"), (2026, 2))
    caso("atuador: troca de 2027.1 nao larga nada e volta a alerta",
         t["detalhe"].get("ultimo_resultado") is None and t["estado"] == "alerta", str(t))
    t = _atuador(_tarefa("largar", "2027.1"), (2026, 2))
    caso("atuador: remover nao depende do semestre (segue)",
         t["detalhe"].get("ultimo_resultado") == "CHEGOU_AO_NAVEGADOR", str(t))
    t = _atuador(_tarefa("matricular", "2026.2"), (2026, 2))
    caso("atuador: mesmo semestre confirmado -> segue para o navegador (guarda nao trava demais)",
         t["detalhe"].get("ultimo_resultado") == "CHEGOU_AO_NAVEGADOR", str(t))

    # ---- corridas: a checagem de semestre demora (SIGAA lento) ----
    import time as _time   # noqa: E402
    _sv_chk = tm.checar_semestre_de_acao

    def _lento(per, *x, **k):
        _time.sleep(0.4)
        return True, ""
    tm.checar_semestre_de_acao = _lento
    _vig_teste[0] = (2026, 2)

    def _corrida_cancelar():
        async def f():
            o = _orq()
            t = _tarefa("matricular", "2026.2")
            o.tarefas[t["id"]] = t
            await o._fila.put(t["id"])
            wk = _aio.create_task(o._worker_atuador(0))
            await _aio.sleep(0.1)                     # atuador dentro da checagem
            cancelou = await o.cancelar(t["id"])
            await _aio.sleep(0.8)
            wk.cancel()
            return cancelou, t
        return _aio.run(f())
    cancelou, t = _corrida_cancelar()
    caso("cancelar DURANTE a checagem de semestre: nao matricula",
         cancelou and t["estado"] == "cancelada"
         and t["detalhe"].get("ultimo_resultado") is None, str(t))

    def _duplicada():
        async def f():
            o = _orq()
            o.n_atuadores = 2
            chamadas = []
            o._executar_sync = lambda *x, **k: (chamadas.append(1), {"resultado": "matriculada"})[1]
            o._marcar_resolvido = lambda *x, **k: None
            o._notificar = lambda *x, **k: None
            t = _tarefa("matricular", "2026.2")
            o.tarefas[t["id"]] = t
            await o._fila.put(t["id"])
            await o._fila.put(t["id"])                # mesmo id duas vezes
            ws = [_aio.create_task(o._worker_atuador(i)) for i in (0, 1)]
            await _aio.sleep(1.2)
            for w in ws:
                w.cancel()
            return chamadas
        return _aio.run(f())
    caso("mesma tarefa duas vezes na fila: navegador abre UMA vez", len(_duplicada()) == 1)

    def _corrida_executar():
        async def f():
            o = _orq()
            t = _tarefa("vigiar", "2026.2")
            t.update(estado="alerta", de_verdade=False, auto=False)
            t["detalhe"]["pode_agir"] = True
            o.tarefas[t["id"]] = t
            ex = _aio.create_task(o.executar(t["id"]))
            await _aio.sleep(0.1)
            await o.cancelar(t["id"])
            r = await ex
            return r, t, o._fila.qsize()
        return _aio.run(f())
    r, t, n = _corrida_executar()
    caso("cancelar durante 'executar': nao enfileira", r is False and n == 0
         and t["estado"] == "cancelada", str(t))
    tm.checar_semestre_de_acao = _sv_chk

    # ---- vigia: automática de 2027.1 bloqueada volta a agir quando 2027.1 vira vigente
    class _AlunoLimpo:
        horarios_proibidos = {}
        def avaliar_alvo(self, cod, **k):
            return {"ok": True, "problemas": []}
        def componente_equivalente(self, cod):
            return [cod]

    def _vigia():
        msgs = []
        async def f():
            o = _orq()
            o.aluno = _AlunoLimpo()
            o._notificar = lambda *x, **k: msgs.append("notif")
            o._acordar_vigia, o._intervalo_vigia = _aio.Event(), 0.05
            sv_ev = _ps.evento
            _ps.evento = lambda tid, niv, msg: (msgs.append(msg), sv_ev(tid, niv, msg))[1]
            t = _tarefa("vigiar", "2027.1")
            t.update(estado="vigiando", de_verdade=False, auto=True)
            o.tarefas[t["id"]] = t
            lp = _aio.create_task(o._laco_vigia())
            await _aio.sleep(0.4)                     # varias passadas com 2026.2 vigente
            antes = (t["estado"], o._fila.qsize(), msgs.count("notif"))
            _vig_teste[0] = (2027, 1)                 # virou o semestre
            await _aio.sleep(0.4)
            depois = (t["estado"], o._fila.qsize(), msgs.count("notif"))
            lp.cancel()
            _ps.evento = sv_ev
            return antes, depois, t
        return _aio.run(f())
    _sv_busca = tm._buscar_uma_vez
    tm._buscar_uma_vez = lambda dep, niv, ano, per: [
        {"codigo": "ENE0304", "turma": "01", "livres": 50, "ocupadas": 0, "ofertadas": 50,
         "horario": "5M34", "docente": "X"}] if (ano, per) == (2027, 1) else []
    _vig_teste[0] = (2026, 2)
    try:
        antes, depois, t = _vigia()
    finally:
        tm._buscar_uma_vez = _sv_busca
    caso("vigia: auto de 2027.1 com 2026.2 vigente -> alerta, NAO enfileira, notifica 1x",
         antes == ("alerta", 0, 1), str(antes))
    caso("vigia: quando 2027.1 vira vigente, a mesma tarefa passa a agir (sem renotificar)",
         depois == ("na_fila", 1, 1), str(depois) + " " + str(t["detalhe"]))
finally:
    (_ps.salvar_tarefa, _ps.evento, tm.periodo_vigente_confirmado, tm.oferta_publicada,
     tm.preferencia_periodo, _cr.obter, _cr.perfil_navegador) = _sv_o

print("== confirmacao velha do vigente nao libera acao")
_sv_vig2 = (tm._ler_vigente_sigaa, tm._VIGENTE_LIDO, dict(tm._cache_per))
try:
    import json as _json   # noqa: E402
    from datetime import datetime as _dt, timedelta as _td   # noqa: E402
    _tmpd2 = _pl.Path(tempfile.mkdtemp())
    tm._VIGENTE_LIDO = _tmpd2 / "periodo_vigente.json"
    tm._ler_vigente_sigaa = lambda timeout: None            # SIGAA fora
    tm._cache_per.clear()
    tm._VIGENTE_LIDO.write_text(_json.dumps({"vigente": "2026.2", "lido_em":
        (_dt.now() - _td(hours=5)).isoformat(timespec="seconds")}), encoding="utf-8")
    ok, mot = tm.checar_semestre_de_acao((2026, 2))
    caso("ultima confirmacao de 5 h atras + SIGAA fora -> nao age", not ok and "3 h" in mot, mot)
    caso("...mas para EXIBIR ainda vale", tm.periodo_vigente() == (2026, 2))
    tm._cache_per.clear()
    tm._VIGENTE_LIDO.write_text(_json.dumps({"vigente": "2026.2", "lido_em":
        (_dt.now() - _td(minutes=40)).isoformat(timespec="seconds")}), encoding="utf-8")
    caso("confirmacao de 40 min atras + SIGAA sobrecarregado -> age",
         tm.checar_semestre_de_acao((2026, 2))[0])
    tm._cache_per.clear()
    tm._registrar_vigente((2027, 1))                       # busca de turmas renovou
    caso("busca de turmas renova a confirmacao (formulario traz o vigente)",
         tm.checar_semestre_de_acao((2027, 1))[0] and not tm.checar_semestre_de_acao((2026, 2))[0])
    caso("_vigente_do_form le os campos do formulario",
         tm._vigente_do_form({"formTurma:inputAno": "2026", "formTurma:inputPeriodo": "2"}) == (2026, 2))
finally:
    tm._ler_vigente_sigaa, tm._VIGENTE_LIDO = _sv_vig2[0], _sv_vig2[1]
    tm._cache_per.clear(); tm._cache_per.update(_sv_vig2[2])

print("== ementa: falha do SIGAA nao vira 'sem ementa' no cache")
import ementas as _em   # noqa: E402
_sv_c = _em.prereq.consultar
try:
    _em.prereq.consultar = lambda c: {"codigo": c, "nome": "", "nome_completo": "", "ementa": ""}
    caso("ficha sem nome (home do SIGAA) -> None", _em.baixar("ENE0304") is None)
    _em.prereq.consultar = lambda c: {"codigo": "ENE0066", "nome": "X", "nome_completo": "X", "ementa": "y"}
    caso("ficha de outro codigo -> None", _em.baixar("ENE0304") is None)
    _em.prereq.consultar = lambda c: {"codigo": c, "nome": "CIRC", "nome_completo": "CIRCUITOS", "ementa": ""}
    _r = _em.baixar("ENE0304")
    caso("ficha valida sem ementa -> sem_ementa", bool(_r and _r.get("sem_ementa")))
finally:
    _em.prereq.consultar = _sv_c

print("== ementa na ficha (HTML real reduzido)")
import prereq as _pq   # noqa: E402
from bs4 import BeautifulSoup as _BS   # noqa: E402
_td = _BS("<table><tr><th>Ementa/Descri&#231;&#227;o:</th><td>1. Introdu&ccedil;&atilde;o\nHist&oacute;rico;  Aprendizado\n\n\n\n2. Redes<br/>Perceptron</td></tr></table>",
          "lxml").find_all("td")[0]
caso("ementa preserva quebras e entidades",
     _pq._texto_multilinha(_td) == "1. Introdução\nHistórico; Aprendizado\n\n2. Redes\nPerceptron",
     repr(_pq._texto_multilinha(_td)))

print("== calendario: extração dos PDFs da SAA (texto real guardado)")
import calendario as _cal   # noqa: E402
import calendario_saa as _cs   # noqa: E402
from datetime import datetime as _DT, timedelta as _TD   # noqa: E402
_txt = lambda n: (_cs.DIR_TXT / n).read_text(encoding="utf-8")   # noqa: E731
_e262 = {j["tipo"]: j for j in _cs.extrair([_txt("2026_2_Calend_Mat_Grad_25_06_2026.txt")], "2026.2")["janelas"]}
caso("2026.2: 1ª etapa 27/07 07h a 29/07 23h59 (as datas que o robô já usava)",
     (_e262["solicitacao"]["inicio"], _e262["solicitacao"]["fim"]) == ("2026-07-27T07:00", "2026-07-29T23:59"))
caso("2026.2: rematrícula 03/08 07h a 04/08 23h59",
     (_e262["rematricula"]["inicio"], _e262["rematricula"]["fim"]) == ("2026-08-03T07:00", "2026-08-04T23:59"))
caso("2026.2: extraordinária 07/08 10h a 14/08 23h59",
     (_e262["extraordinaria"]["inicio"], _e262["extraordinaria"]["fim"]) == ("2026-08-07T10:00", "2026-08-14T23:59"))
_r271 = _cs.extrair([_txt("2027_1_Calend_Mat_Grad_11_12_2026.txt"),
                     _txt("2027_1_Calend_Atv_Grad_11_12_2026.txt")], "2027.1")
_e271 = {j["tipo"]: j for j in _r271["janelas"]}
caso("2027.1: o PDF diz '01/03/2026' por engano -> 1ª etapa termina em 01/03/2027",
     _e271["solicitacao"]["fim"] == "2027-03-01T23:59", str(_e271.get("solicitacao")))
caso("2027.1: extraordinária abre às 14h (não 10h) de 10/03",
     _e271["extraordinaria"]["inicio"] == "2027-03-10T14:00")
caso("2027.1: aulas 15/03 a 16/07, trancamento parcial até 15/05",
     _e271["aulas"]["inicio"].startswith("2027-03-15") and _e271["aulas"]["fim"].startswith("2027-07-16")
     and _e271["trancamento_parcial"]["fim"].startswith("2027-05-15"))
caso("2027.1: os dois PDFs concordam e nada fora de ordem", _r271["problemas"] == [], str(_r271["problemas"]))
caso("validação: falta extraordinária e ordem trocada são apontadas",
     len(_cs.validar([{"tipo": "solicitacao", "inicio": "2027-03-06T07:00", "fim": "2027-03-07T23:59"},
                      {"tipo": "rematricula", "inicio": "2027-03-01T07:00", "fim": "2027-03-02T23:59"},
                      {"tipo": "aulas", "inicio": "2027-03-15T00:00", "fim": "2027-07-16T23:59"}], "2027.1")) >= 2)
_lst = _cs.listar('<a href="https://saa.unb.br/wp-content/uploads/2026/06/2026_2_Calend_Mat_Grad_15_06_2026.pdf">a</a>'
                  '<a href="https://saa.unb.br/wp-content/uploads/2026/06/2026_2_Calend_Mat_Grad_25_06_2026.pdf">b</a>'
                  '<a href="https://saa.unb.br/wp-content/uploads/2025/09/2023_2_Calend_Mat_Grad_05_07_2023_v2.pdf">c</a>'
                  '<a href="https://saa.unb.br/wp-content/uploads/2025/09/2024_1_Calend_Ativ_Grad_23_09_24.pdf">d</a>')
caso("listar: fica a versão mais nova; aceita _v2 e ano com 2 dígitos",
     _lst[("2026.2", "mat")]["versao"] == "2026-06-25" and _lst[("2023.2", "mat")]["versao"] == "2023-07-05v2"
     and _lst[("2024.1", "atv")]["versao"] == "2024-09-23")

print("== calendario: modo do robô e alertas de prazo (datas fixas)")
_sv_dir = _cal.DIR
try:
    _cal.DIR = _pl.Path(tempfile.mkdtemp())
    _cal.salvar({"periodo": "2027.1", "fontes": [], "conferido": False, "problemas": [],
                 "janelas": _r271["janelas"]})
    _s = _cal.situacao(_DT(2026, 12, 13, 15, 0))
    caso("13/12/2026: modo planejamento, próxima é a 1ª etapa de 2027.1",
         _s["modo"] == "planejamento" and _s["proxima_matricula"]["tipo"] == "solicitacao"
         and _s["periodo_matricula"] == "2027.1" and _s["conferir"] == ["2027.1"], str(_s["proxima_matricula"]))
    _s = _cal.situacao(_DT(2027, 2, 25, 9, 0))
    caso("25/02/2027: 1ª etapa aberta -> modo matrícula", _s["modo"] == "matricula"
         and _s["abertas"][0]["tipo"] == "solicitacao")
    _s = _cal.situacao(_DT(2027, 3, 3, 15, 0))
    caso("03/03/2027: entre etapas -> planejamento, próxima é a rematrícula",
         _s["modo"] == "planejamento" and _s["proxima_matricula"]["tipo"] == "rematricula"
         and "entre etapas" in _s["fase"], _s["fase"])
    _s = _cal.situacao(_DT(2027, 3, 10, 13, 59))
    caso("10/03 13h59: extraordinária ainda fechada", _s["modo"] == "planejamento")
    _s = _cal.situacao(_DT(2027, 3, 10, 14, 0))
    caso("10/03 14h00: extraordinária aberta", _s["modo"] == "matricula"
         and _s["abertas"][0]["tipo"] == "extraordinaria")
    _s = _cal.situacao(_DT(2027, 4, 1))
    caso("abril/2027: sem próxima matrícula -> aviso de calendário não publicado",
         _s["modo"] == "planejamento" and _s["proxima_matricula"] is None and _s["aviso"])
    _env = set()
    _a = _cal.alertas_devidos(_DT(2027, 2, 17, 8, 0), _env)
    caso("7 dias antes: 1 alerta (7d) da 1ª etapa",
         len(_a) == 1 and _a[0]["chave"].endswith("|7d") and "solicitacao" in _a[0]["chave"], str([x["chave"] for x in _a]))
    _env |= {_a[0]["chave"]}
    caso("o mesmo alerta não repete", _cal.alertas_devidos(_DT(2027, 2, 17, 9, 0), _env) == [])
    _a = _cal.alertas_devidos(_DT(2027, 2, 24, 6, 30), set())
    caso("robô religado 30 min antes: só o aviso de 1h sai (7d e 1d ficam calados)",
         len(_a) == 1 and _a[0]["chave"].endswith("|1h") and len(_a[0]["calar"]) == 2)
    _a = _cal.alertas_devidos(_DT(2027, 2, 24, 7, 5), set())
    caso("na abertura: alerta 'abriu'", any(x["quando"] == "abriu" for x in _a))
    _a = _cal.alertas_devidos(_DT(2027, 3, 1, 23, 10), set())
    caso("1h antes do fim da 1ª etapa: alerta 'fecha'", any(x["quando"] == "fecha" for x in _a))
    _a = _cal.alertas_devidos(_DT(2027, 3, 3, 12, 30), set())
    caso("resultado da matrícula: alerta 'saiu'", any(x["quando"] == "saiu" for x in _a))
    _tit, _tx = _cal.texto_alerta(next(x for x in _cal.alertas_devidos(_DT(2027, 3, 10, 13, 0), set())
                                       if x["quando"] == "antes"))
    caso("texto do alerta: nome, hora certa e aviso de datas não conferidas",
         "Extraordinária" in _tit and "14h" in _tx and "não conferidas" in _tx, _tit + " | " + _tx)
    _ics = _cal.ics("2027.1")
    caso(".ics: 1ª etapa às 07h de 24/02/2027, com lembrete",
         "DTSTART;TZID=America/Sao_Paulo:20270224T070000" in _ics and "VALARM" in _ics)
    try:
        _cal.confirmar("2027.1", [{"tipo": "solicitacao", "inicio": "2027-03-02T07:00", "fim": "2027-03-01T23:59"}])
        caso("confirmar recusa início depois do fim", False)
    except ValueError:
        caso("confirmar recusa início depois do fim", True)
    _jj = [dict(j) for j in _r271["janelas"]]
    _cal.confirmar("2027.1", _jj)
    _c = _cal.carregar("2027.1")
    caso("conferir sem mudar nada: conferido, sem marca de correção manual",
         _c["conferido"] and not _c.get("fonte_manual"))
    _jj[0] = {**_jj[0], "inicio": "2027-02-24T08:00"}
    _cal.confirmar("2027.1", _jj)
    caso("corrigir uma data: fica marcado como correção manual", _cal.carregar("2027.1").get("fonte_manual") is True)

    # orquestrador: o laço do calendário notifica uma vez e grava o que enviou
    _sv_ps = (_ps.evento,)
    _ps.evento = lambda tid, niv, msg: {"ts": "", "tarefa_id": tid, "nivel": niv, "msg": msg}
    _o = _oq.Orquestrador.__new__(_oq.Orquestrador)
    _o._ESTADO_CAL = _cal.DIR / "estado.json"
    _notifs, _emit = [], []
    _o._notificar = lambda t, x: _notifs.append(t)

    async def _em2(m):
        _emit.append(m)
    _o._emitir = _em2
    _aio.run(_o._tick_calendario(_DT(2027, 2, 23, 8, 0), checar_saa=False))
    _aio.run(_o._tick_calendario(_DT(2027, 2, 23, 8, 1), checar_saa=False))
    caso("laço: alerta de 1 dia sai uma vez só, e a GUI recebe o calendário novo",
         len(_notifs) == 1 and "1ª etapa" in _notifs[0] and any(m.get("tipo") == "calendario" for m in _emit),
         str(_notifs))
    _ps.evento = _sv_ps[0]
finally:
    _cal.DIR = _sv_dir

print("== docentes: nomes do SIGAA x nome que o aluno marcou")
from dominio import docentes as _dc   # noqa: E402
caso("separa vários docentes e tira a carga",
     _dc.separar("FULANO DE TAL (30h), CICLANO SILVA (30h)") == ["FULANO DE TAL", "CICLANO SILVA"]
     and _dc.separar("ARTUR NOGUEIRA DE SAO JOSE (60h)") == ["ARTUR NOGUEIRA DE SAO JOSE"])
caso("'Artur São José' casa com 'ARTUR NOGUEIRA DE SAO JOSE'",
     _dc.casa("Artur São José", "ARTUR NOGUEIRA DE SAO JOSE"))
caso("'Artur' sozinho NÃO pega todo Artur", not _dc.casa("Artur", "ARTUR NOGUEIRA DE SAO JOSE"))
caso("nome diferente não casa", not _dc.casa("Artur Souza", "ARTUR NOGUEIRA DE SAO JOSE"))
caso("vetar vence evitar na mesma turma",
     _dc.nivel(["A B", "C D"], {"c d": "evitar", "a b": "vetar"})[0] == "vetar")

print("== planejador: arranjos, travas e professores")
from dominio import planejador as _pj   # noqa: E402
_T, _M, _P = _pj.Turma, _pj.Materia, _pj.Preferencias


def _base():
    return [
        _M("AAA0001", peso=3, ch=60, turmas=[_T("AAA0001", "01", "24M12", ["FULANO BOMBA"]),
                                            _T("AAA0001", "02", "35M12", ["BELTRANO BOM"]),
                                            _T("AAA0001", "03", "24T23", ["CICLANO"])]),
        _M("BBB0001", peso=2, ch=60, turmas=[_T("BBB0001", "01", "24M12", ["X Y"]),
                                            _T("BBB0001", "02", "6M1234", ["Z W"])]),
        _M("CCC0001", peso=1, ch=60, turmas=[_T("CCC0001", "01", "35M12", ["K L"])]),
    ]


def _sem_choque(arr):
    m = 0
    for t in arr["turmas"]:
        mk = _pj.mascara(t["horario"])
        if m & mk:
            return False
        m |= mk
    return True


_r = _pj.montar(_base())
caso("todos os arranjos sem choque", _r["arranjos"] and all(_sem_choque(a) for a in _r["arranjos"]))
caso("o melhor tem as 3 matérias", len(_r["arranjos"][0]["materias"]) == 3, str(_r["arranjos"][0]["materias"]))
caso("no máximo 12 arranjos e até 3 variações por conjunto",
     len(_r["arranjos"]) <= 12 and max(sum(1 for a in _r["arranjos"] if a["materias"] == b["materias"])
                                        for b in _r["arranjos"]) <= 3)
caso("ordenados do melhor para o pior",
     all(_r["arranjos"][i]["score"] >= _r["arranjos"][i + 1]["score"] for i in range(len(_r["arranjos"]) - 1)))
_r = _pj.montar(_base(), _P(professores={"Fulano Bomba": "vetar"}))
caso("professor vetado nunca aparece",
     not any(t["codigo"] == "AAA0001" and t["turma"] == "01" for a in _r["arranjos"] for t in a["turmas"]))
_b = _base(); _b[0].travada = "01"
_r = _pj.montar(_b, _P(professores={"Fulano Bomba": "vetar"}))
caso("turma travada vence o veto (e avisa)",
     all(t["turma"] == "01" for a in _r["arranjos"] for t in a["turmas"] if t["codigo"] == "AAA0001")
     and any("vetado" in x for x in _r["arranjos"][0]["avisos"]), str(_r["arranjos"][0]["avisos"]))
caso("turma travada não oferece reserva",
     all(not t["reservas"] for a in _r["arranjos"] for t in a["turmas"] if t["codigo"] == "AAA0001"))
_b = [_M("AAA0001", peso=3, ch=60, turmas=[_T("AAA0001", "01", "24M12", ["FULANO BOMBA"]),
                                           _T("AAA0001", "02", "24T23", ["CICLANO"])])]
_r = _pj.montar(_b, _P(professores={"Fulano Bomba": "evitar"}))
caso("'evitar': com alternativa, o melhor arranjo usa a outra turma",
     _r["arranjos"][0]["turmas"][0]["turma"] == "02")
_b[0].excluidas = {"02"}
_r = _pj.montar(_b, _P(professores={"Fulano Bomba": "evitar"}))
caso("'evitar': sem alternativa, entra com aviso",
     _r["arranjos"][0]["turmas"][0]["turma"] == "01" and _r["arranjos"][0]["turmas"][0]["evitar"]
     and any("evitar" in x for x in _r["arranjos"][0]["avisos"]))
_r = _pj.montar(_base(), _P(proibidos=[{"dias": "24", "turno": "M"}]))
caso("horário proibido nunca entra",
     not any(t["horario"] == "24M12" for a in _r["arranjos"] for t in a["turmas"]))
_b = _base(); _b[0].preciso = True; _b[1].preciso = True; _b[0].travada = "01"; _b[1].travada = "01"
_r = _pj.montar(_b)
caso("travas que chocam: diagnóstico claro e o plano não some",
     any("chocam" in e for e in _r["erros"]) and _r["arranjos"], str(_r["erros"]))
caso("...e as 'preciso' viram opcionais com aviso",
     any("não cabem juntas" in e for e in _r["erros"]))
_b = _base() + [_M("DDD0001", peso=2, ch=30, coreqs=["EEE0001"],
                   turmas=[_T("DDD0001", "01", "6T12", [])]),
                _M("EEE0001", peso=1, ch=30, turmas=[_T("EEE0001", "01", "6T34", [])])]
_r = _pj.montar(_b)
caso("co-requisito: todo arranjo com DDD tem EEE",
     all("EEE0001" in a["materias"] for a in _r["arranjos"] if "DDD0001" in a["materias"])
     and any("DDD0001" in a["materias"] for a in _r["arranjos"]))
_r = _pj.montar(_b[:4])
caso("co-requisito fora do plano: matéria sai com o motivo",
     "co-requisito" in _r["fora"].get("DDD0001", ""), _r["fora"].get("DDD0001", ""))
_b = _base(); _b[1].grupo = "g1"; _b[2].grupo = "g1"
_r = _pj.montar(_b)
caso("equivalentes: nunca as duas no mesmo arranjo",
     not any({"BBB0001", "CCC0001"} <= set(a["materias"]) for a in _r["arranjos"]))
_r = _pj.montar(_base(), _P(ch_max=120))
caso("CH máxima: no máximo 120h", all(a["ch"] <= 120 for a in _r["arranjos"]))
_b = [_M("AAA0001", peso=2, ch=60, turmas=[_T("AAA0001", "01", "2M12 4M12"), _T("AAA0001", "02", "2T12 4T12")]),
      _M("BBB0001", peso=2, ch=60, turmas=[_T("BBB0001", "01", "3M12 5M12"), _T("BBB0001", "02", "2M34 4M34")])]
_r = _pj.montar(_b)
caso("menos dias no campus vem primeiro (seg/qua em vez de 4 dias)",
     _r["arranjos"][0]["n_dias"] == 2 and _r["arranjos"][0]["dias"] == ["Seg", "Qua"], str(_r["arranjos"][0]["dias"]))
_r = _pj.montar(_b, _P(turnos={"M": -1}, peso_dias=0))
caso("preferência de turno: evitando a manhã, AAA vai para a tarde",
     next(t for t in _r["arranjos"][0]["turmas"] if t["codigo"] == "AAA0001")["turma"] == "02")
_r = _pj.montar(_base(), _P(max_nos=5))
caso("limite de busca: avisa que cortou", _r["truncado"])
_r = _pj.montar([_M("SEM0001", ch=60, turmas=[_T("SEM0001", "01", "")]), _base()[0]])
caso("turma sem horário entra com aviso",
     "SEM0001" in _r["arranjos"][0]["materias"] and any("sem horário" in x for x in _r["arranjos"][0]["avisos"]))
_r = _pj.montar([_M("NAD0001"), _M("FAL0001", consulta_falhou=True), _base()[0]])
caso("sem oferta x consulta que falhou têm motivos diferentes",
     "sem oferta" in _r["fora"]["NAD0001"] and "falhou" in _r["fora"]["FAL0001"])
_b = [_M("AAA0001", turmas=[_T("AAA0001", "01", "24M12")]), _M("BBB0001", turmas=[_T("BBB0001", "01", "4M2")])]
_r = _pj.montar(_b)
caso("par que nunca cabe junto é apontado (e cada uma aparece em arranjo separado)",
     _r["incompativeis"] == [["AAA0001", "BBB0001"]]
     and not any({"AAA0001", "BBB0001"} <= set(a["materias"]) for a in _r["arranjos"]), str(_r["incompativeis"]))
_r = _pj.montar(_base())
_a0 = _r["arranjos"][0]
_bb = next(t for t in _a0["turmas"] if t["codigo"] == "BBB0001")
caso("reservas: só turmas que cabem no resto do arranjo",
     all(not (_pj.mascara(rv["horario"]) & sum(_pj.mascara(t["horario"]) for t in _a0["turmas"] if t["codigo"] != "BBB0001"))
         for rv in _bb["reservas"]))
import itertools as _it, random as _rd   # noqa: E402,E401


def _forca_bruta(mats, pref):
    """Spec: todas as combinações válidas; por conjunto as `variacoes` melhores; top K."""
    proib = _pj.mascara_regras(pref.proibidos)
    viav = []
    for m in mats:
        ops, mot, _ = _pj._opcoes(m, pref, proib)
        if ops:
            viav.append((m, ops))
    w = _pj.P_DIA * pref.peso_dias
    por = {}
    for esc in _it.product(*[[None] + ops for _m2, ops in viav]):
        sel = [(m, o) for (m, _), o in zip(viav, esc) if o is not None]
        if not sel or any(m.preciso and o is None for (m, _), o in zip(viav, esc)):
            continue
        cods = {m.codigo for m, _ in sel}
        gr = [m.grupo for m, _ in sel if m.grupo]
        if len(gr) != len(set(gr)) or (pref.ch_max and sum(m.ch for m, _ in sel) > pref.ch_max):
            continue
        if any(c not in cods for m, _ in sel for c in m.coreqs):
            continue
        mk = 0
        ok = True
        for _m3, o in sel:
            if mk & o.mask:
                ok = False
                break
            mk |= o.mask
        if not ok:
            continue
        nd = sum(1 for d in _pj._DIAS if mk & _pj.MASCARA_DIA[d])
        sc = sum(m.peso * _pj.P_MATERIA + o.pts for m, o in sel) - w * nd
        por.setdefault(frozenset(cods), []).append(round(sc, 6))
    todos = sorted((s for v in por.values() for s in sorted(v, reverse=True)[:pref.variacoes]), reverse=True)
    return todos[:pref.k]


_rd.seed(7)
_ruins = []
for _caso in range(40):
    _ms = []
    for _i in range(_rd.randint(3, 6)):
        _ts = [_T(f"R{_i}", f"{_j:02d}", f"{''.join(sorted(_rd.sample('23456', 2)))}{_rd.choice('MTN')}{_rd.choice(['12', '34', '23'])}",
                  [_rd.choice(["PROF BOMBA", "PROF BOM", "PROF OK"])]) for _j in range(1, _rd.randint(2, 4) + 1)]
        _ms.append(_M(f"R{_i}", peso=_rd.randint(1, 3), ch=_rd.choice([30, 60, 90]), turmas=_ts,
                      grupo=_rd.choice([None, None, None, "g"]), preciso=_rd.random() < .15))
    if _rd.random() < .3 and len(_ms) > 2:
        _ms[0].coreqs = [_ms[1].codigo]
    _pf = _P(turnos={"M": _rd.choice([-1, 0, 1]), "N": _rd.choice([-1, 0])}, peso_dias=_rd.choice([0, 1, 2]),
             ch_max=_rd.choice([None, 180, 240]), professores={"Prof Bomba": _rd.choice(["evitar", "vetar"])},
             proibidos=_rd.choice([[], [{"dias": "6", "turno": "N"}]]), k=8, variacoes=2)
    _esp = _forca_bruta(_ms, _pf)
    _got = _pj.montar(_ms, _pf)
    if not _esp and any(m.preciso for m in _ms):
        continue                          # o motor cai no modo "sem preciso" (testado acima)
    _sc = [round(a["score"], 1) for a in _got["arranjos"]]
    if _sc != [round(x, 1) for x in _esp]:
        _ruins.append((_caso, _sc, [round(x, 1) for x in _esp]))
caso("40 casos aleatórios: os arranjos batem com a força bruta (top K, até N por conjunto)",
     not _ruins, str(_ruins[:2]))

print("== planejamento: aluno projetado, estado salvo e plano armado (sem rede)")
import planejamento as _pl   # noqa: E402
_sv_pl = (_pl.ARQ, _pl.ARQ_PROF, _pl.ARQ_COMP, _pl.turmas_depto, _pl._vigente, _pl.componente)
try:
    _tmpp = _pl_dir = _pl.Path(tempfile.mkdtemp())
    _pl.ARQ, _pl.ARQ_PROF, _pl.ARQ_COMP = _tmpp / "p.json", _tmpp / "prof.json", _tmpp / "comp.json"
    _pl._vigente = lambda: (2026, 2)
    _pl.componente = lambda cod, rede=True: None
    _al = Aluno.__new__(Aluno)
    _al.dados = {"aprovadas": ["ENE0067", "MAT0025"], "cursando": {"ENE0066": {}}}
    _al.aprovadas, _al.cursando = {"ENE0067", "MAT0025"}, {"ENE0066": {"turma": "01", "horario": "35M12"}}
    _al.equivalencias = {"ENE0067": ["CIC0242"]}
    _al.corequisitos, _al.horarios_proibidos, _al.interesses = {}, [], []
    _grafo = {"nodes": [
        {"id": "ENE0304", "name": "CIRCUITOS", "hours": 60, "tipo": "obrigatoria", "level": 4,
         "prereq_expr": "( ( ENE0066 E ENE0067 ) OU ( ENE0066 E CIC0242 ) )"},
        {"id": "ENE0282", "name": "LAB", "hours": 30, "tipo": "obrigatoria", "level": 4,
         "prereq_expr": "( CIC0242 )"},
        {"id": "ENE0900", "name": "AVANCADA", "hours": 60, "tipo": "obrigatoria", "level": 8,
         "prereq_expr": "( ENE0304 )"},
        {"id": "ENE0777", "name": "OPTATIVA", "hours": 60, "tipo": "optativa", "level": 0, "prereq_expr": "-"}]}
    _est = _pl.atualizar("2027.1", {"materias": [{"codigo": "ene0304", "peso": 9}, {"codigo": "xx"},
                                                 {"codigo": "ENE0282"}, {"codigo": "ENE0900"},
                                                 {"codigo": "ENE0777", "travada": "02"},
                                                 {"codigo": "ENE0066"}]})
    caso("estado salvo: código normalizado, lixo fora, peso limitado a 3",
         [m["codigo"] for m in _est["materias"]] == ["ENE0304", "ENE0282", "ENE0900", "ENE0777", "ENE0066"]
         and _est["materias"][0]["peso"] == 3)
    _linhas = [
        {"codigo": "ENE0304", "turma": "01", "horario": "35M12", "docente": "FULANO BOMBA (60h)", "ofertadas": 40},
        {"codigo": "ENE0304", "turma": "02", "horario": "24T23", "docente": "BELTRANO (60h)", "ofertadas": 40},
        {"codigo": "ENE0282", "turma": "01", "horario": "6M12", "docente": "A B (30h)", "ofertadas": 20},
        {"codigo": "ENE0282", "turma": "01", "horario": "6M34", "docente": "C D (30h)", "ofertadas": 20},
        {"codigo": "ENE0900", "turma": "01", "horario": "2M12", "docente": "E F (60h)", "ofertadas": 20},
        {"codigo": "ENE0777", "turma": "01", "horario": "4M12", "docente": "G H (60h)", "ofertadas": 20},
        {"codigo": "ENE0777", "turma": "02", "horario": "4N12", "docente": "I J (60h)", "ofertadas": 20}]
    _pl.turmas_depto = lambda dep, per, rede=True, **k: (_linhas, True)
    _mats, _info, _docs = _pl.preparar("2027.1", _al, _grafo, _pl.estado("2027.1"), {}, rede=False)
    caso("ENE0304: condicional a passar em ENE0066 (em curso, marcada 'vou passar')",
         any("ENE0066" in x for x in _info["ENE0304"]["avisos"]) and not _info["ENE0304"]["bloqueio"],
         str(_info["ENE0304"]))
    caso("ENE0282: pré-requisito só por equivalência vira aviso (o SIGAA pode recusar)",
         any("equivalência" in x for x in _info["ENE0282"]["avisos"]) and not _info["ENE0282"]["bloqueio"])
    caso("ENE0900: depende de ENE0304 (do mesmo plano) -> falta pré-requisito",
         "ENE0304" in (_info["ENE0900"]["bloqueio"] or ""))
    caso("ENE0066 (em curso, 'vou passar'): não entra no plano de 2027.1",
         "cursando" in (_info["ENE0066"]["bloqueio"] or ""))
    caso("linhas repetidas da mesma turma: horário e docentes unidos",
         _info["ENE0282"]["turmas"][0]["horario"] == "6M12 6M34"
         and _info["ENE0282"]["turmas"][0]["docentes"] == ["A B", "C D"])
    caso("optativa ganha aviso de prioridade da 1ª etapa",
         any("1ª etapa" in x for x in _info["ENE0777"]["avisos"]))
    _pl.atualizar("2027.1", {"vou_passar": {"ENE0066": False}})
    _mats, _info, _docs = _pl.preparar("2027.1", _al, _grafo, _pl.estado("2027.1"), {}, rede=False)
    caso("desmarcar 'vou passar' em ENE0066: ENE0304 fica sem pré-requisito, e ENE0066 pode ser refeita",
         "ENE0066" in (_info["ENE0304"]["bloqueio"] or "") and not _info["ENE0066"]["bloqueio"])
    _pl.atualizar("2027.1", {"vou_passar": {"ENE0066": True}})
    _r = _pl.montar("2027.1", _al, _grafo, rede=False)
    _a0 = _r["resultado"]["arranjos"][0]
    caso("montar: melhor arranjo com ENE0304, ENE0282 e a optativa travada em T02",
         set(_a0["materias"]) == {"ENE0304", "ENE0282", "ENE0777"}
         and next(t for t in _a0["turmas"] if t["codigo"] == "ENE0777")["turma"] == "02", str(_a0["materias"]))
    try:
        _pl.salvar_plano("2027.1", "A", 99)
        caso("salvar arranjo inexistente é recusado", False)
    except ValueError:
        caso("salvar arranjo inexistente é recusado", True)
    _pl.salvar_plano("2027.1", "a", 0)
    try:
        _pl.armar("2027.1", "A")
        caso("armar sem conta ativa é recusado", False)
    except ValueError:
        caso("armar sem conta ativa é recusado", True)
    _pl.armar("2027.1", "A", conta="teste")
    _arm = _pl.armado_de("2027.1")
    caso("o plano armado fica preso à conta que armou", _arm.get("conta") == "teste")
    caso("armar: obrigatórias primeiro, optativa por último, reservas depois da principal",
         [i["codigo"] for i in _arm["itens"]][-1] == "ENE0777"
         and all(i["turmas"][0] == next(t["turma"] for t in _a0["turmas"] if t["codigo"] == i["codigo"])
                 for i in _arm["itens"]), str(_arm["itens"]))
    caso("resumo do plano para o alerta", _pl.resumo_para_alerta("2027.1").startswith("Plano A: ENE0282 T01"),
         _pl.resumo_para_alerta("2027.1"))
    _pp = _pl.salvar_professores([{"nome": "Fulano Bomba", "nivel": "vetar"}, {"nome": "x", "nivel": "vetar"},
                                  {"nome": "fulano  bomba", "nivel": "evitar"}, {"nome": "Ciclano", "nivel": "odiar"}])
    caso("professores: nome curto, repetido ou nível inválido ficam fora", _pp == [{"nome": "Fulano Bomba", "nivel": "vetar", "obs": ""}])
    _r = _pl.montar("2027.1", _al, _grafo, rede=False)
    caso("professor vetado some da montagem (ENE0304 vai para a T02)",
         next(t for t in _r["resultado"]["arranjos"][0]["turmas"] if t["codigo"] == "ENE0304")["turma"] == "02")

    # equivalência em curso respeita o 'vou passar' da matéria que de fato está em curso
    _al2 = Aluno.__new__(Aluno)
    _al2.dados = {"aprovadas": [], "cursando": {"AAA0001": {}}}
    _al2.aprovadas, _al2.cursando = set(), {"AAA0001": {"turma": "01", "horario": "2M12"}}
    _al2.equivalencias = {"AAA0001": ["BBB0001"]}
    _al2.corequisitos, _al2.horarios_proibidos, _al2.interesses = {"CCC0001": ["AAA0001"]}, [], []
    _g2 = {"nodes": [{"id": c, "name": c, "hours": 60, "tipo": "obrigatoria", "level": 1, "prereq_expr": "-"}
                     for c in ("BBB0001", "CCC0001")]}
    _e2 = {"materias": _pl._limpa_materias([{"codigo": "BBB0001"}, {"codigo": "CCC0001"}]),
           "vou_passar": {"AAA0001": False}, "prefs": _pl._limpa_prefs({}), "planos": {}, "armado": None}
    _m2, _i2, _d2 = _pl.preparar("2027.1", _al2, _g2, _e2, {}, rede=False)
    caso("equivalente da matéria em curso que você marcou que NÃO vai passar pode entrar no plano",
         "cursando" not in (_i2["BBB0001"]["bloqueio"] or ""), str(_i2["BBB0001"]))
    _e2["vou_passar"] = {"AAA0001": True}
    _m2, _i2, _d2 = _pl.preparar("2027.1", _al2, _g2, _e2, {}, rede=False)
    caso("... e fica bloqueado se você vai passar nela", "cursando" in (_i2["BBB0001"]["bloqueio"] or ""))
    _sv_vig = _pl._vigente
    _pl._vigente = lambda: (2027, 1)          # planejando o PRÓPRIO semestre vigente
    _m2, _i2, _d2 = _pl.preparar("2027.1", _al2, _g2, _e2, {}, rede=False)
    caso("semestre vigente: co-requisito que você já cursa não precisa entrar junto",
         _i2["CCC0001"]["coreqs"] == [], str(_i2["CCC0001"]))
    _pl._vigente = _sv_vig
    try:
        _pl.atualizar("2027.1", [1])
        caso("estado malformado do cliente levanta erro (o servidor responde plano_erro)", False)
    except ValueError:
        caso("estado malformado do cliente levanta erro (o servidor responde plano_erro)", True)
    caso("peso infinito vindo do cliente não estoura", _pl._limpa_materias([{"codigo": "ENE0304", "peso": float("inf")}])[0]["peso"] == 2)

    print("== plano armado: execução na abertura da extraordinária (simulada)")
    _sv_dir2 = _cal.DIR
    _cal.DIR = _tmpp / "cal"
    _cal.salvar({"periodo": "2027.1", "fontes": [], "conferido": False, "problemas": [],
                 "janelas": _r271["janelas"]})
    _o = _oq.Orquestrador.__new__(_oq.Orquestrador)
    _o._ESTADO_CAL = _tmpp / "estado_cal.json"
    _o.conta, _o.aluno, _o.tarefas = "teste", _al, {}
    _o._acordar_vigia = _aio.Event()
    _notifs, _criadas, _cancel = [], [], []
    _o._notificar = lambda t, x: _notifs.append((t, x))

    async def _nada(*a, **k):
        return {}

    _sync = {"ok": False, "erro": "login_falhou"}
    _syncs, _syncs_kw = [], []

    async def _sincronizar(**kw):
        _syncs.append(dict(_sync))
        _syncs_kw.append(kw)
        return dict(_sync)

    async def _criar(d):
        t = {"id": f"t{len(_criadas)}", "estado": "vigiando", "codigo": d["codigo"], "detalhe": {},
             "periodo": d["periodo"], "conta": "teste"}
        _criadas.append(d)
        _o.tarefas[t["id"]] = t
        return t

    async def _canc(tid):
        _cancel.append(tid)
        _o.tarefas[tid]["estado"] = "cancelada"
    _o._emitir, _o._evento, _o.sincronizar_matricula = _em2, _nada, _sincronizar
    _o.criar_tarefa, _o.cancelar = _criar, _canc
    _sv_ev = _ps.evento
    _ps.evento = lambda tid, niv, msg: {"ts": "", "tarefa_id": tid, "nivel": niv, "msg": msg}
    _aio.run(_o._plano_armado(_DT(2027, 3, 10, 14, 1)))
    _aio.run(_o._plano_armado(_DT(2027, 3, 10, 14, 2)))
    caso("datas não conferidas: NÃO executa e avisa uma vez só",
         not _criadas and len([n for n in _notifs if "não executado" in n[0]]) == 1, str(_notifs))
    try:
        _cal.confirmar("2027.1", [{"tipo": "extraordinaria", "inicio": "2027-03-10T14:00:00+00:00",
                                   "fim": "2027-03-15T23:59"}])
        caso("data com fuso é recusada (o robô compara com a hora local)", False)
    except ValueError:
        caso("data com fuso é recusada (o robô compara com a hora local)", True)
    _cal.confirmar("2027.1")
    _aio.run(_o._plano_armado(_DT(2027, 3, 10, 13, 59)))
    caso("antes das 14h: nada acontece", not _criadas)
    _al.cursando = {"ENE0282": {"turma": "01", "horario": "6M12"}, "XYZ0001": {"turma": "01", "horario": "24T23"}}
    _o.conta = "outra"
    _aio.run(_o._plano_armado(_DT(2027, 3, 10, 14, 0)))
    caso("conta ativa diferente da que armou: NÃO executa (e nem tenta ler a matrícula)",
         not _criadas and not _syncs and any("outra conta" in n[1] for n in _notifs), str(_notifs[-1:]))
    _o.conta = "teste"
    _aio.run(_o._plano_armado(_DT(2027, 3, 10, 14, 0)))
    caso("sem conseguir ler a matrícula no SIGAA: NÃO age e não gasta o plano",
         not _criadas and len(_syncs) == 1 and "executado" not in (_pl.armado_de("2027.1") or {}))
    _aio.run(_o._plano_armado(_DT(2027, 3, 10, 14, 1)))
    caso("nova tentativa só depois de 2 min (não martela o login)", len(_syncs) == 1)
    _sync = {"ok": True}
    _aio.run(_o._plano_armado(_DT(2027, 3, 10, 14, 2)))
    caso("na abertura: cria 'monitorar e matricular' só do que você ainda não tem",
         [d["codigo"] for d in _criadas] == ["ENE0304", "ENE0777"]
         and all(d["modo"] == "matricular" and d["periodo"] == "2027.1" for d in _criadas), str(_criadas))
    caso("reserva que choca com a matrícula real é descartada (ENE0304 T02 x XYZ0001)",
         "02" not in _criadas[0]["turmas"], str(_criadas[0]["turmas"]))
    caso("o vigia é acordado na hora", _o._acordar_vigia.is_set())
    caso("na abertura o plano lê só o atestado (sem as notas, que custam segundos)",
         _syncs_kw and all(k.get("notas") is False for k in _syncs_kw), str(_syncs_kw))
    _n0 = len(_criadas)
    _aio.run(_o._plano_armado(_DT(2027, 3, 10, 14, 5)))
    caso("o mesmo plano armado nunca roda duas vezes", len(_criadas) == _n0)
    _o._ESTADO_CAL.rename(_o._ESTADO_CAL.with_suffix(".bak"))
    _aio.run(_o._plano_armado(_DT(2027, 3, 10, 14, 9)))
    caso("nem se o arquivo de estado do calendário sumir (o plano guarda que já rodou)",
         len(_criadas) == _n0)
    _o._ESTADO_CAL.with_suffix(".bak").rename(_o._ESTADO_CAL)
    _aio.run(_o._plano_armado(_DT(2027, 3, 16, 0, 5)))
    caso("janela fechou: as automações do plano que sobraram são canceladas",
         sorted(_cancel) == sorted(t for t in _o.tarefas if t.startswith("t")), str(_cancel))
    _ps.evento = _sv_ev
    _cal.DIR = _sv_dir2
finally:
    _pl.ARQ, _pl.ARQ_PROF, _pl.ARQ_COMP, _pl.turmas_depto, _pl._vigente, _pl.componente = _sv_pl

print("== sincronização: Minhas Notas (Relatório de Notas do SIGAA)")
import matricula_sync as _ms   # noqa: E402
# forma REAL do relatório (15/12/2026): uma tabela por semestre, caption = período;
# disciplina sem nota vem com MENOS células (sem as de nota). Códigos fictícios.
_raw = [{"periodo": "2030.2", "linhas": [
            ["AAA0101", "TEORIA X", "MM", "--", "6", "--"],
            ["AAA0102", "TEORIA Y", "MM", "MM", "0", "APROVADO(A)"],
            ["AAA0103", "LABORATÓRIO X", "--", "0", "--"],
            ["AAA0104", "TEORIA Z", "SR", "SR", "0", "REPROVADO(A)"]]},
        {"periodo": "2030.1", "linhas": [
            ["AAA0102", "TEORIA Y", "II", "II", "16", "REPROVADO(A) POR FALTAS"],
            ["AAA0105", "TEORIA W", "MS", "MS", "0", "Aprovado(a)"]]},
        {"periodo": "lixo", "linhas": [["Voltar", "SIGAA", "Imprimir"], ["AAA0106", "SÓ DUAS"], "x", None]},
        "nao-dict", None]
_nt = _ms.interpretar_notas(_raw)
caso("relatório: 6 linhas de disciplina, inclusive a sem nota (menos células); lixo fora",
     [(n["periodo"], n["codigo"]) for n in _nt] == [("2030.2", "AAA0101"), ("2030.2", "AAA0102"),
     ("2030.2", "AAA0103"), ("2030.2", "AAA0104"), ("2030.1", "AAA0102"), ("2030.1", "AAA0105")], str(_nt))
caso("situação = ÚLTIMA célula (a linha curta não vira '0')",
     next(n for n in _nt if n["codigo"] == "AAA0103")["situacao"] == "--")
caso("aprovadas do relatório: só APROVADO (refeita e aprovada conta; reprovada não)",
     _ms.aprovadas_no_relatorio(_nt) == {"AAA0102", "AAA0105"})
caso("classifica as situações do SIGAA (e desconhecida/sem nota = None)",
     [_ms.resultado(s) for s in ("APROVADO(A)", "REPROVADO(A) POR FALTAS", "REPROVADO POR MÉDIA E FALTAS",
      "TRANCADO(A)", "CANCELADO", "APROVEITADO (CUMPRIU)", "DISPENSADO", "--", "MATRICULADO", "", None,
      "EM ESPERA", "APROVEITAMENTO INDEFERIDO")]
     == ["aprovado", "reprovado", "reprovado", "trancado", "cancelado", "aprovado", "aprovado",
         None, None, None, None, None, None])
caso("entrada malformada não derruba", _ms.interpretar_notas(None) == [] and _ms.interpretar_notas("x") == [])

_tmpn = _pl.Path(tempfile.mkdtemp())
_dn = _tmpn / "dados_aluno.json"
_base_n = {"matricula": "000", "aprovadas": ["AAA0105", "MAN0001"],
           "cursando": {"AAA0101": {"turma": "01", "horario": "24M34", "nome": "Teoria X", "local": "s1"},
                        "AAA0102": {"turma": "05", "horario": "3M12", "nome": "Teoria Y", "local": "s2"},
                        "AAA0104": {"turma": "02", "horario": "24T23", "nome": "Teoria Z", "local": "s3"}},
           "equivalencias": {"AAA0102": ["BBB0102"]}, "aproveitamentos": [{"codigo": "FFF0001"}]}
_txt0 = _json.dumps(_base_n, ensure_ascii=False, indent=2)
_dn.write_text(_txt0, encoding="utf-8")
_rn = _ms.aplicar_notas(_dn, _nt)
_dd = _json.loads(_dn.read_text(encoding="utf-8"))
caso("aplicar notas: a aprovada entra no fim das aprovadas, sem duplicar a que já estava",
     _rn["mudou"] and _rn["novas_aprovadas"] == ["AAA0102"] and _dd["aprovadas"] == ["AAA0105", "MAN0001", "AAA0102"],
     str(_dd["aprovadas"]))
caso("... nunca remove aprovada local que o relatório não lista (aproveitamento, histórico)",
     "MAN0001" in _dd["aprovadas"])
caso("... a aprovada sai do 'em curso'; a sem nota fica; a reprovada também fica (só aviso)",
     sorted(_dd["cursando"]) == ["AAA0101", "AAA0104"] and _rn["saem_do_cursando"] == ["AAA0102"]
     and _rn["resultado_final_em_curso"] == [{"codigo": "AAA0104", "situacao": "REPROVADO(A)"}], str(_rn))
caso("... o resto do arquivo é preservado, e o backup é o arquivo de ANTES",
     _dd["equivalencias"] == _base_n["equivalencias"] and _dd["aproveitamentos"] == _base_n["aproveitamentos"]
     and _dn.with_suffix(".json.bak").read_text(encoding="utf-8") == _txt0
     and not (_tmpn / "dados_aluno.json.tmp").exists())
_txt1 = _dn.read_text(encoding="utf-8")
_rn2 = _ms.aplicar_notas(_dn, _nt)
caso("rodar de novo: nada muda e o arquivo nem é regravado", not _rn2["mudou"]
     and _dn.read_text(encoding="utf-8") == _txt1)
for _ruim in ([], None):
    try:
        _ms.aplicar_notas(_dn, _ruim)
        caso("relatório vazio NÃO grava", False)
    except RuntimeError:
        caso("relatório vazio NÃO grava", _dn.read_text(encoding="utf-8") == _txt1)
_dn.write_text(_json.dumps({**_base_n, "aprovadas": "AAA0105"}), encoding="utf-8")
_txt2 = _dn.read_text(encoding="utf-8")
try:
    _ms.aplicar_notas(_dn, _nt)
    caso("'aprovadas' malformado: não mexe no arquivo", False)
except RuntimeError:
    caso("'aprovadas' malformado: não mexe no arquivo", _dn.read_text(encoding="utf-8") == _txt2)

# atestado: o que o relatório já dá como aprovado não volta para o cursando
_sv_nome = _ms._nome_limpo
_ms._nome_limpo = lambda cod, atual: atual or cod      # sem rede
_dn.write_text(_txt0, encoding="utf-8")
_mats = [{"codigo": "AAA0101", "turma": "01", "horario": "24M34", "local": "s1", "nome_bruto": ""},
         {"codigo": "AAA0102", "turma": "05", "horario": "3M12", "local": "s2", "nome_bruto": ""}]
_rc = _ms.aplicar_cursando(_dn, _mats, excluir={"AAA0102"})
caso("atestado + excluir: aprovada não volta ao 'em curso'",
     sorted(_json.loads(_dn.read_text(encoding="utf-8"))["cursando"]) == ["AAA0101"]
     and _rc["excluidas_aprovadas"] == ["AAA0102"], str(_rc))
_dn.write_text(_txt0, encoding="utf-8")
_rc = _ms.aplicar_cursando(_dn, _mats[1:], excluir={"aaa0102"})
caso("... se TODAS já foram aprovadas, o 'em curso' fica vazio (a leitura era plausível)",
     _json.loads(_dn.read_text(encoding="utf-8"))["cursando"] == {} and _rc["mudou"])
try:
    _ms.aplicar_cursando(_dn, [{"codigo": "AAA0101", "horario": ""}])
    caso("atestado vazio/implausível continua NÃO gravando", False)
except RuntimeError:
    caso("atestado vazio/implausível continua NÃO gravando", True)

# sincronizar(): as duas leituras, as gravações e as falhas independentes
_sv_ler = (_ms.ler_matricula, _ms.ler_notas)
_chamou = []


def _cenario(mats, notas):
    def _lm(page):
        _chamou.append("atestado")
        if isinstance(mats, Exception):
            raise mats
        return mats

    def _ln(page):
        _chamou.append("notas")
        if isinstance(notas, Exception):
            raise notas
        return notas
    _ms.ler_matricula, _ms.ler_notas = _lm, _ln


try:
    _dn.write_text(_txt0, encoding="utf-8")
    _dn.with_suffix(".json.bak").unlink()
    _cenario(_mats, _nt)
    _rs = _ms.sincronizar(None, _dn)
    _dd = _json.loads(_dn.read_text(encoding="utf-8"))
    caso("sync completo: ok, cursando real sem a aprovada, aprovada lançada",
         _rs["ok"] and _rs["notas"]["ok"] and sorted(_dd["cursando"]) == ["AAA0101"]
         and "AAA0102" in _dd["aprovadas"], str(_rs))
    caso("... um backup só, com o arquivo de antes do sync",
         _dn.with_suffix(".json.bak").read_text(encoding="utf-8") == _txt0)
    _dn.write_text(_txt0, encoding="utf-8")
    _cenario(RuntimeError("atestado aberto, mas sem disciplinas matriculadas"), _nt)
    _rs = _ms.sincronizar(None, _dn)
    _dd = _json.loads(_dn.read_text(encoding="utf-8"))
    caso("atestado falhou (fim de semestre): ok=False, mas as notas entram e a aprovada sai do em curso",
         not _rs["ok"] and "sem disciplinas" in _rs["erro"] and _rs["notas"]["ok"]
         and "AAA0102" in _dd["aprovadas"] and sorted(_dd["cursando"]) == ["AAA0101", "AAA0104"], str(_rs))
    _dn.write_text(_txt0, encoding="utf-8")
    _cenario(_mats, RuntimeError("nao abri o relatorio de notas"))
    _rs = _ms.sincronizar(None, _dn)
    _dd = _json.loads(_dn.read_text(encoding="utf-8"))
    caso("notas falharam: o atestado vale como antes (ok=True) e o erro das notas vem à parte",
         _rs["ok"] and not _rs["notas"]["ok"] and sorted(_dd["cursando"]) == ["AAA0101", "AAA0102"]
         and _dd["aprovadas"] == _base_n["aprovadas"], str(_rs))
    _dn.write_text(_json.dumps({**_base_n, "aprovadas": "AAA0105"}), encoding="utf-8")
    _cenario(_mats, _nt)
    _rs = _ms.sincronizar(None, _dn)
    _dd = _json.loads(_dn.read_text(encoding="utf-8"))
    caso("gravar as notas falhou: a aprovada NÃO é tirada do em curso (não some dos dois)",
         _rs["ok"] and not _rs["notas"]["ok"] and "AAA0102" in _dd["cursando"]
         and _rs["resumo"]["excluidas_aprovadas"] == [], str(_rs))
    _dn.write_text(_txt0, encoding="utf-8")
    _chamou.clear()
    _cenario(_mats, _nt)
    _rs = _ms.sincronizar(None, _dn, notas=False)
    caso("notas=False: nem abre o relatório", _chamou == ["atestado"] and "notas" not in _rs, str(_chamou))
finally:
    _ms.ler_matricula, _ms.ler_notas = _sv_ler
    _ms._nome_limpo = _sv_nome

# orquestrador: reação ao resultado (eventos, notificação, recarga do aluno)
_o = _oq.Orquestrador.__new__(_oq.Orquestrador)
_o.conta, _o.aluno = "teste", None
_evs, _nts, _recarregou = [], [], []


async def _ev(tid, niv, msg):
    _evs.append((niv, msg))
_o._evento = _ev
_o._notificar = lambda t, x: _nts.append((t, x))
_sv_cr = (_cr.obter, _cr.dados_aluno_path, _cr.perfil_navegador, _oq._carregar_aluno)
_cr.obter = lambda conta: {"SIGAA_USER": "u", "SIGAA_PASS": "p"}
_cr.dados_aluno_path = lambda conta: _dn
_cr.perfil_navegador = lambda conta: _tmpn / "perfil-x"
_oq._carregar_aluno = lambda conta: _recarregou.append(conta) or "ALUNO_NOVO"
try:
    _o._sync_matricula_sync = lambda perfil, cred, dp, notas=True: {
        "ok": False, "erro": "RuntimeError: atestado aberto, mas sem disciplinas matriculadas",
        "notas": {"ok": True, "mudou": True, "novas_aprovadas": ["AAA0102"], "saem_do_cursando": ["AAA0102"],
                  "resultado_final_em_curso": [{"codigo": "AAA0104", "situacao": "REPROVADO(A)"}]}}
    _r = _aio.run(_o.sincronizar_matricula())
    caso("orquestrador: atestado falhou mas as notas mudaram -> recarrega o aluno e devolve ok=False",
         _r["ok"] is False and _recarregou == ["teste"] and _o.aluno == "ALUNO_NOVO")
    caso("... avisa a aprovação lançada (evento + notificação) e a reprovada que ficou em curso",
         any(n == "ok" and "AAA0102" in m for n, m in _evs) and _nts and "AAA0102" in _nts[0][1]
         and any(n == "aviso" and "AAA0104" in m for n, m in _evs), str(_evs))
    _evs.clear(); _nts.clear(); _recarregou.clear()
    _o._sync_matricula_sync = lambda perfil, cred, dp, notas=True: {
        "ok": True, "resumo": {"mudou": False},
        "notas": {"ok": True, "mudou": False, "novas_aprovadas": [], "saem_do_cursando": [],
                  "resultado_final_em_curso": [{"codigo": "AAA0104", "situacao": "REPROVADO(A)"}]}}
    _aio.run(_o.sincronizar_matricula())
    caso("... com o atestado lido, sem novidade: sem notificação e sem aviso falso de 'em curso'",
         not _nts and not any(n == "aviso" for n, m in _evs), str(_evs))
    _evs.clear()
    _o._sync_matricula_sync = lambda perfil, cred, dp, notas=True: {
        "ok": True, "resumo": {"mudou": False}, "notas": {"ok": False, "erro": "RuntimeError: x"}}
    _aio.run(_o.sincronizar_matricula())
    caso("... falha ao ler as notas vira aviso, sem derrubar o sync",
         any(n == "aviso" and "notas" in m for n, m in _evs), str(_evs))
finally:
    _cr.obter, _cr.dados_aluno_path, _cr.perfil_navegador, _oq._carregar_aluno = _sv_cr

_mm = [_M(f"M{i:02d}0001", peso=1 + i % 3, ch=60,
          turmas=[_T(f"M{i:02d}0001", f"0{j}", f"{2 + (i + j) % 5}{'MTN'[j % 3]}{1 + (i % 3)}{2 + (i % 3)}")
                  for j in range(1, 6)]) for i in range(10)]
import time as _tm   # noqa: E402
_t0 = _tm.time()
_r = _pj.montar(_mm)
caso("10 matérias x 5 turmas responde rápido (< 5 s)", _tm.time() - _t0 < 5 and _r["arranjos"],
     f"{_tm.time() - _t0:.2f}s, {_r['nos']} nós, truncado={_r['truncado']}")

print()
print("FALHAS:", falhas if falhas else "nenhuma")
sys.exit(1 if falhas else 0)
