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
caso("ENM0217 conta como cursando (equivalencia da ENM0121)",
     a.status("ENM0217") == "cursando (equivalencia)")
caso("grade tem 5 disciplinas", len(a.grade) == 5)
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

print()
print("FALHAS:", falhas if falhas else "nenhuma")
sys.exit(1 if falhas else 0)
