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
v = a.avaliar_alvo("ENM0120", horario="46T23")
caso("Mecanica 1 T02 recusada por choque com SSTD",
     not v["ok"] and any("ENE0068" in p for p in v["problemas"]), str(v["problemas"]))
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
if _gp.exists():   # dados reais (local): reproduz o historico oficial de 07/08/2026
    c = ig.cenarios(a.dados, _json.loads(_gp.read_text(encoding="utf-8")))
    caso("historico oficial reproduzido: 1245/3900h = 31,92%",
         c["hoje"]["integralizado"] == 1245 and c["hoje"]["percentual"] == 31.92, str(c["hoje"]))
    caso("+ Introducao ao Direito 1 (FDD0006 -> FDD0155): 1305h = 33,46%",
         c["com_previstos"]["integralizado"] == 1305
         and c["com_previstos"]["percentual"] == 33.46, str(c["com_previstos"]))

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

print()
print("FALHAS:", falhas if falhas else "nenhuma")
sys.exit(1 if falhas else 0)
