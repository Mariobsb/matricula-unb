"""Verifica pre-requisitos e co-requisitos de disciplinas na base PUBLICA.

Sem login. Usa a busca publica de componentes, abre o detalhe de cada codigo
e cruza os pre-requisitos com o que voce ja foi aprovado.

    python prereq.py VIS0217 CDT1105 ECL0055
    python prereq.py --lista alvos.txt
"""

from __future__ import annotations

import argparse
import re
import sys
import time

import requests
from bs4 import BeautifulSoup

from common import UA, log

URL = "https://sigaa.unb.br/sigaa/public/componentes/busca_componentes.jsf"

# Aprovadas no historico (nao inclui as que voce esta cursando agora:
# pre-requisito exige APROVACAO, nao matricula).
APROVADAS = {
    "CIC0004", "MAT0025", "FTD0021", "IQD0126", "IQD0125", "MAT0026",
    "IFD0171", "IFD0173", "FTD0018", "MAT0031", "EST0023", "MAT0027",
    "ENM0190", "CIC0090", "IFD0175", "IFD0177", "IFD0179", "ENM0126",
    "ENE0082", "ENE0067", "MAT0053",
}
CURSANDO = {"CIC0229", "ENE0066", "ENE0068", "ENM0128", "CIC0231"}

# Equivalencias das aprovadas, lidas da ficha publica do componente. Sem isto o
# verificador diz "NAO CUMPRE" para disciplina cujo pre-requisito voce ja
# cumpriu por equivalencia - foi o que aconteceu com a cerveja (IQD0004 pede
# IQD0058, e a IQD0125 que ele cursou E equivalente a IQD0058).
EQUIVALENTES_DAS_APROVADAS = {
    "IQD0125": ["IQD0058", "IQD0153", "IQD0245"],
    "ENM0120": ["ENM0203"],
    "ENM0203": ["ENM0120"],
}

# conjunto efetivo: o que voce cursou, mais o que isso vale por equivalencia
CUMPRIDAS = set(APROVADAS)
for _base, _equivs in EQUIVALENTES_DAS_APROVADAS.items():
    if _base in APROVADAS:
        CUMPRIDAS.update(_equivs)


def _campos(form) -> dict:
    d = {}
    for e in form.find_all(["input", "select"]):
        n = e.get("name")
        if not n or (e.get("type") or "").lower() == "submit":
            continue
        if e.name == "select":
            o = e.find("option", selected=True) or e.find("option")
            d[n] = o.get("value", "") if o else ""
        else:
            d[n] = e.get("value", "")
    return d


def _texto_multilinha(el) -> str:
    """Texto de uma celula preservando quebras (<br> e \n crus), sem espacos
    sobrando e com no maximo uma linha em branco seguida."""
    for br in el.find_all("br"):
        br.replace_with("\n")
    t = el.get_text().replace("\xa0", " ")
    t = "\n".join(re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in t.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def consultar(codigo: str, tentativas: int = 3) -> dict | None:
    for t in range(1, tentativas + 1):
        try:
            s = requests.Session()
            s.headers.update({"User-Agent": UA})
            s.get("https://sigaa.unb.br/sigaa/public/home.jsf", timeout=40)
            r = s.get(URL, timeout=40)
            sopa = BeautifulSoup(r.text, "lxml")
            d = _campos(sopa.find("form"))
            d["form:nivel"] = "G"
            d["form:checkCodigo"] = "on"
            for k in d:
                if re.search(r"j_id_jsp_\d+_11$", k):
                    d[k] = codigo
            d["form:btnBuscarComponentes"] = "Buscar Componentes"
            r2 = s.post(URL, data=d, timeout=60, headers={"Referer": URL})

            sopa2 = BeautifulSoup(r2.text, "lxml")
            tab = sopa2.find("table", class_="listagem")
            if not tab:
                raise RuntimeError("sem listagem")

            # o link de detalhe carrega o id interno no onclick do jsfcljs.
            # A busca por codigo pode devolver mais de uma linha: prefere a linha
            # cujo codigo bate exatamente (senao, o primeiro link, como antes).
            linha = None
            for tr in tab.find_all("tr"):
                tds0 = tr.find_all("td")
                if tds0 and tds0[0].get_text(strip=True).upper() == codigo.upper():
                    linha = tr
                    break
            alvo_id, param = None, None
            for a in (linha or tab).find_all(["a", "img", "input"]):
                oc = a.get("onclick") or ""
                m = re.search(r"'id':'(\d+)'", oc)
                if m:
                    alvo_id = m.group(1)
                    m2 = re.search(r"\{'(formListagemComponentes:[^']+)'", oc)
                    param = m2.group(1) if m2 else None
                    break
            if not alvo_id:
                raise RuntimeError("sem link de detalhe")

            form2 = sopa2.find("form", id="formListagemComponentes")
            d2 = _campos(form2) if form2 else {}
            d2["formListagemComponentes"] = "formListagemComponentes"
            d2["id"] = alvo_id
            if param:
                d2[param] = param
            r3 = s.post(URL, data=d2, timeout=60, headers={"Referer": URL})

            sopa3 = BeautifulSoup(r3.text, "lxml")

            # O detalhe vem em tabela: <td>rotulo:</td><td>valor</td>.
            # Ler o texto corrido embaralha os valores, entao casamos por celula.
            pares: dict[str, str] = {}
            celulas: dict[str, object] = {}
            for tr in sopa3.find_all("tr"):
                tds = tr.find_all(["td", "th"])
                if len(tds) < 2:
                    continue
                rot = re.sub(r"\s+", " ", tds[0].get_text(" ", strip=True))
                rot = rot.replace(":", "").strip().lower()
                val = re.sub(r"\s+", " ",
                             tds[1].get_text(" ", strip=True)).replace("\xa0", " ")
                if rot and rot not in pares:
                    pares[rot] = val.strip()
                    celulas[rot] = tds[1]

            def campo(*chaves):
                for k in pares:
                    if any(re.fullmatch(c, k, re.I) for c in chaves):
                        return pares[k]
                return ""

            # a consulta pública às vezes devolve outra página em silêncio (home,
            # sessão expirada) ou, sem linha exata, a ficha de OUTRO componente.
            # Ficha sem nome, ou com código diferente, não vale: tenta de novo
            # (senão "sem pré-requisito"/"sem ementa" iria para o cache errado).
            cod_ficha = campo(r"c[oó]digo").strip().upper()
            if not campo(r"nome") or (cod_ficha and cod_ficha != codigo.upper()):
                raise RuntimeError("ficha inválida")

            # ementa: mesma ficha, linha "Ementa/Descricao"; o texto vem com
            # quebras de linha cruas (listas numeradas) -> preserva os \n
            ementa = ""
            for k, cel in celulas.items():
                if re.fullmatch(r"ementa(/descri[cç][aã]o)?", k, re.I):
                    ementa = _texto_multilinha(cel)
                    break
            if ementa in ("-", "--"):
                ementa = ""

            return {
                "codigo": codigo,
                "nome": campo(r"nome")[:60],
                "nome_completo": campo(r"nome"),
                "ementa": ementa,
                "pre": campo(r"pr[eé]-?requisitos?"),
                "co": campo(r"co-?requisitos?"),
                "equiv": campo(r"equival[eê]ncias?"),
                # o rótulo da CH vem com a explicação colada ("... &nbsp Total do conjunto...")
                "ch": campo(r"total de carga hor[aá]ria do componente( .*)?",
                            r"carga hor[aá]ria total( .*)?")[:10],
                # "DEPTO ENGENHARIA ELETRICA - BRASÍLIA - 11.01.01.11.03"
                "unidade": campo(r"unidade respons[aá]vel"),
                "tipo_componente": campo(r"tipo do componente curricular"),
            }
        except Exception as e:  # noqa: BLE001
            if t == tentativas:
                log(f"  {codigo}: falhou ({type(e).__name__})", "aviso")
                return None
            time.sleep(3)
    return None


def avaliar(expr: str) -> tuple[str, list[str]]:
    """Extrai os codigos citados e diz se voce cumpre. A expressao pode ter
    E/OU e parenteses; aqui reportamos o que falta, sem tentar resolver a
    logica booleana - a decisao final e do SIGAA."""
    codigos = sorted(set(re.findall(r"\b[A-Z]{2,5}\d{3,5}\b", expr or "")))
    if not codigos:
        return "SEM PRE-REQ", []
    faltam = [c for c in codigos if c not in CUMPRIDAS]
    if not faltam:
        return "CUMPRE", []
    cursando = [c for c in faltam if c in CURSANDO]
    if " OU " in (expr or "").upper() and len(faltam) < len(codigos):
        return "PROVAVEL (ha OU)", faltam
    if cursando and len(faltam) == len(cursando):
        return "SO FALTA CURSANDO", faltam
    return "NAO CUMPRE", faltam


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("codigos", nargs="*")
    args = ap.parse_args()
    if not args.codigos:
        ap.error("informe ao menos um codigo")

    print(f"{'CODIGO':<9} {'VEREDITO':<18} {'CH':<7} PRE-REQUISITOS")
    print("-" * 104)
    for cod in args.codigos:
        info = consultar(cod)
        if not info:
            print(f"{cod:<9} {'SEM RESPOSTA':<18}")
            continue
        veredito, faltam = avaliar(info["pre"])
        pre = re.sub(r"\s+", " ", info["pre"])[:56] or "(nenhum)"
        print(f"{cod:<9} {veredito:<18} {info['ch']:<7} {pre}")
        if faltam:
            print(f"{'':<9} {'':<18} {'':<7} falta: {', '.join(faltam)}")
        co = re.sub(r"\s+", " ", info["co"])[:60]
        if co and co not in ("-", ""):
            print(f"{'':<9} {'':<18} {'':<7} CO-REQUISITO: {co}")
        time.sleep(1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
