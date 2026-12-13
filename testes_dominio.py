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

print()
print("FALHAS:", falhas if falhas else "nenhuma")
sys.exit(1 if falhas else 0)
