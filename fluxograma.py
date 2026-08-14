"""Personaliza o fluxograma do curso com os dados reais do SIGAA.

Le a oferta publica de 2026.2 (turmas, docentes, horarios, vagas), cruza com o
seu historico e injeta tudo no HTML do fluxograma:

  - disciplinas aprovadas ja aparecem marcadas como cursadas
  - as que voce cursa agora aparecem como "em andamento"
  - cada card ganha um selo com o total de vagas livres no semestre
  - o painel de detalhes lista turma, docente, horario e vagas

    python fluxograma.py --html "D:\\Down\\fluxograma_mecatronica_unb_hibrido_multiselecao.html"
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from turmas import buscar

from common import log

DEPTOS = {
    "443": "Eng. Eletrica", "449": "Eng. Mecanica",
    "508": "Ciencia da Computacao", "429": "Faculdade de Tecnologia",
    "518": "Matematica", "524": "Instituto de Fisica",
    "437": "Eng. Civil e Ambiental", "533": "Quimica",
}

APROVADAS = [
    "CIC0004", "MAT0025", "FTD0021", "IQD0126", "IQD0125", "MAT0026",
    "IFD0171", "IFD0173", "FTD0018", "MAT0031", "EST0023", "MAT0027",
    "ENM0190", "CIC0090", "IFD0175", "IFD0177", "IFD0179", "ENM0126",
    "ENE0082", "ENE0067", "MAT0053",
]
CURSANDO = ["CIC0229", "ENE0066"]

# alvos da extraordinaria, para destacar no fluxograma
ALVOS = {
    "ENM0120": "02", "CIC0231": "04", "ENM0128": "02",
    "ENE0068": "02", "CIC0124": "01",
}

# O fluxograma usa o codigo do curriculo novo; a oferta de 2026.2 sai sob o
# codigo antigo. Sem esse mapa o card da Estatica apareceria "nao ofertada".
# Equivalencia confirmada no SIGAA: ENM0120 <-> ENM0203.
EQUIVALENTES = {"ENM0203": "ENM0120"}


def coletar_ofertas() -> dict[str, list[dict]]:
    ofertas: dict[str, list[dict]] = {}
    for dep, nome in DEPTOS.items():
        log(f"lendo oferta de {nome}...", "info")
        try:
            for r in buscar(dep):
                ofertas.setdefault(r["codigo"], []).append({
                    "turma": r["turma"],
                    "docente": re.sub(r"\s*\(\d+h\)\s*$", "", r["docente"]),
                    "horario": r["horario"][:60],
                    "ofertadas": r["ofertadas"],
                    "ocupadas": r["ocupadas"],
                    "livres": r["livres"],
                    "local": r["local"],
                })
        except Exception as e:  # noqa: BLE001
            log(f"  falhou: {type(e).__name__}", "aviso")
    for lista in ofertas.values():
        lista.sort(key=lambda t: -(t["livres"] or -99))
    return ofertas


PATCH = """
<script>
/* ---- dados reais do SIGAA, injetados por fluxograma.py ---- */
const OFERTAS = __OFERTAS__;
const ALVOS = __ALVOS__;
const EQUIV = __EQUIV__;
const REAL = {done: __DONE__, current: __CURRENT__};

/* O card usa o codigo do curriculo, mas a mesma aula pode ser ofertada sob o
   codigo equivalente. Mescla as duas listas para nao esconder vaga. */
function ofertaDe(id){
  const eq = EQUIV[id];
  const proprias = (OFERTAS[id] || []).map(t => Object.assign({cod: id}, t));
  const equivs = eq ? (OFERTAS[eq] || []).map(t => Object.assign({cod: eq}, t)) : [];
  return proprias.concat(equivs)
    .sort((a, b) => (b.livres || 0) - (a.livres || 0));
}
function alvoDe(id){ return ALVOS[id] || ALVOS[EQUIV[id]] || null; }

/* semeia o progresso na primeira abertura, sem sobrescrever suas marcacoes */
(function seed(){
  const vazio = !state.done.length && !state.current.length;
  if (vazio) { state.done = REAL.done.slice(); state.current = REAL.current.slice(); save(); }
})();

/* selo de vagas + marca de alvo em cada card */
nodeSel.each(function(d){
  const g = d3.select(this);
  const turmas = ofertaDe(d.id);
  const livres = turmas.reduce((a,t)=> a + Math.max(0, t.livres||0), 0);
  const alvo = alvoDe(d.id);

  if (turmas.length) {
    const cor = livres > 0 ? '#15803d' : '#b91c1c';
    g.append('rect').attr('x', 8).attr('y', 61).attr('width', 62).attr('height', 15)
      .attr('rx', 7).attr('fill', '#fff').attr('stroke', cor).attr('stroke-width', 1);
    g.append('text').attr('x', 39).attr('y', 72).attr('text-anchor','middle')
      .style('font-size','9px').style('font-weight','800').style('fill', cor)
      .style('pointer-events','none')
      .text(livres > 0 ? `${livres} vaga${livres>1?'s':''}` : 'lotada');
  } else {
    g.append('text').attr('x', 10).attr('y', 72).style('font-size','9px')
      .style('fill','#94a3b8').style('pointer-events','none').text('nao ofertada');
  }

  if (alvo) {
    g.append('rect').attr('x', -5).attr('y', -5).attr('width', 178).attr('height', 84)
      .attr('rx', 14).attr('fill','none').attr('stroke','#7c3aed')
      .attr('stroke-width', 3).attr('stroke-dasharray','6 3')
      .style('pointer-events','none');
    g.append('text').attr('x', 168-6).attr('y', 72).attr('text-anchor','end')
      .style('font-size','9px').style('font-weight','900').style('fill','#7c3aed')
      .style('pointer-events','none').text(`ALVO T${alvo}`);
  }
});

/* painel de detalhes: acrescenta a oferta real do semestre */
const _openModal = openModal;
openModal = function(d){
  _openModal(d);
  document.getElementById('ofertaBox')?.remove();
  const turmas = ofertaDe(d.id);
  const box = document.createElement('div');
  box.id = 'ofertaBox';
  box.style.marginTop = '14px';
  let html = '<strong>Oferta 2026.2</strong>';
  if (EQUIV[d.id]) {
    html += `<p class="mini">Tambem ofertada sob o codigo equivalente `
         + `<b>${EQUIV[d.id]}</b> (confirmado no SIGAA).</p>`;
  }
  if (!turmas.length) {
    html += '<p class="mini">Nao ofertada neste semestre.</p>';
  } else {
    html += '<table style="width:100%;border-collapse:collapse;font-size:12px;margin-top:6px">'
         + '<tr style="text-align:left;border-bottom:1px solid #e2e8f0">'
         + '<th>Turma</th><th>Docente</th><th>Horario</th><th style="text-align:right">Vagas</th></tr>';
    for (const t of turmas) {
      const livre = t.livres === null ? '?' : t.livres;
      const cor = (t.livres||0) > 0 ? '#15803d' : '#b91c1c';
      const ehAlvo = alvoDe(d.id) === t.turma && t.cod === (ALVOS[d.id] ? d.id : EQUIV[d.id]);
      const marca = ehAlvo ? ' style="background:#f3e8ff"' : '';
      const rotulo = t.cod === d.id ? t.turma : `${t.cod} T${t.turma}`;
      html += `<tr${marca} style="border-bottom:1px solid #f1f5f9">`
           + `<td style="padding:4px 0"><strong>${rotulo}</strong>`
           + `${ehAlvo ? ' 🎯' : ''}</td>`
           + `<td>${t.docente || '-'}</td><td>${t.horario}</td>`
           + `<td style="text-align:right;color:${cor};font-weight:800">`
           + `${livre}/${t.ofertadas ?? '?'}</td></tr>`;
    }
    html += '</table>';
  }
  box.innerHTML = html;
  document.getElementById('modalDeps').parentElement.after(box);
};

update();
</script>
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--html", required=True, help="caminho do fluxograma original")
    ap.add_argument("--saida", help="onde gravar (padrao: ao lado, com sufixo)")
    args = ap.parse_args()

    origem = Path(args.html)
    if not origem.exists():
        log(f"nao achei {origem}", "erro")
        return 1

    ofertas = coletar_ofertas()
    log(f"{len(ofertas)} componentes com oferta em 2026.2", "ok")

    print("\n" + "=" * 96)
    print("DOCENTES DAS SUAS DISCIPLINAS")
    print("=" * 96)
    interesse = {**{c: t for c, t in ALVOS.items()},
                 "CIC0229": "01", "ENE0066": "05"}
    for cod, turma_alvo in interesse.items():
        print(f"\n{cod}")
        for t in ofertas.get(cod, []):
            marca = " <<<" if t["turma"] == turma_alvo else "    "
            livres = t["livres"] if t["livres"] is not None else "?"
            print(f"  T{t['turma']:<3}{marca} {str(livres):>3} vagas  "
                  f"{t['docente'][:38]:<38} {t['horario'][:34]}")

    html = origem.read_text(encoding="utf-8")
    patch = (PATCH
             .replace("__OFERTAS__", json.dumps(ofertas, ensure_ascii=False))
             .replace("__ALVOS__", json.dumps(ALVOS))
             .replace("__EQUIV__", json.dumps(EQUIVALENTES))
             .replace("__DONE__", json.dumps(APROVADAS))
             .replace("__CURRENT__", json.dumps(CURSANDO)))
    if "</body>" not in html:
        log("HTML sem </body>; nao sei onde injetar", "erro")
        return 1
    novo = html.replace("</body>", patch + "\n</body>")

    saida = Path(args.saida) if args.saida else (
        origem.parent / (origem.stem + "_MARIO_2026-2.html"))
    saida.write_text(novo, encoding="utf-8")
    log(f"\ngerado: {saida}", "ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
