"""Orquestrador: fila de tarefas, um atuador (motor sincrono envolvido) e
sentinelas de vaga (consulta publica, sem login).

Decisoes aprovadas em 12/08: o motor bot.py fica INTACTO (sincrono, chamado
via asyncio.to_thread); paralelismo real de atuadores fica para a Fase 2.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import credenciais
import persistencia
from dominio.elegibilidade import Aluno

RAIZ = Path(__file__).resolve().parent


def _carregar_aluno(matricula: str | None) -> Aluno:
    """Aluno da conta ativa. Sem dados academicos -> perfil minimo (checagem
    de elegibilidade fica limitada, mas nao inventa historico de outro aluno)."""
    p = credenciais.dados_aluno_path(matricula)
    if p:
        return Aluno(p)
    a = Aluno.__new__(Aluno)
    a.dados = {"nome": "(conta sem dados acadêmicos)", "matricula": matricula or "?",
               "curso": "?"}
    a.aprovadas, a.cursando, a.equivalencias = set(), {}, {}
    a.corequisitos, a.horarios_proibidos, a.interesses = {}, [], []
    return a

# resultados do motor -> estado terminal da tarefa
_TERMINAL = {
    "matriculada": "concluida",
    "ja_matriculado": "concluida",
    "ensaio_parou_antes_de_confirmar": "concluida",
    "retirada": "concluida",
    "trancada": "concluida",
    "cancelada": "cancelada",
    "sem_vaga": "sem_vaga",
    "linha_nao_encontrada": "sem_vaga",
    "nao_encontrada": "sem_vaga",
}

# prefixo de codigo -> unidade do SIGAA (deptos.json tem a lista completa)
DEPTO_POR_PREFIXO = {
    "ENM": "449", "ENE": "443", "CIC": "508", "EPR": "760", "VIS": "498",
    "IQD": "610", "CDT": "643", "MAT": "518", "IFD": "524", "FTD": "429",
    "ECL": "467", "GEM": "471", "CEL": "464", "ZOO": "472", "BOT": "462",
    "FIT": "469", "EFL": "433", "NUT": "424", "FAV": "363", "ADM": "327",
    "CCA": "333", "FGA": "673",
}


def _depto_de(codigo: str, informado: str | None) -> str | None:
    return informado or DEPTO_POR_PREFIXO.get(codigo[:3].upper())


class Orquestrador:
    def __init__(self, emitir):
        """`emitir` e uma corrotina: await emitir(dict) -> broadcast na GUI."""
        self._emitir = emitir
        credenciais.importar_env_se_vazio()
        self.conta = credenciais.ativa()
        self.aluno = _carregar_aluno(self.conta)
        self.tarefas: dict[str, dict] = {}
        self._fila: asyncio.Queue[str] = asyncio.Queue()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._rodando = False
        self._intervalo_vigia = 90
        # sinal para forcar uma passada imediata do vigia (botao Atualizar)
        self._acordar_vigia = asyncio.Event()
        # codigos matriculados nesta sessao (+ equivalentes), para o auto nao
        # matricular duas vezes no mesmo conteudo por equivalencia
        self._resolvidos: set[str] = set()
        # --- paralelismo ---
        self.n_atuadores = 3                     # pool; configuravel
        self._wids_vivos: set[int] = set()       # workers realmente rodando
        self._claims: dict[str, str] = {}        # chave_conteudo -> tarefa_id
        self.saude: dict[int, dict] = {}         # wid -> {estado, tarefa, ultima}
        # --- circuit breaker (falha de login em cascata sob carga) ---
        self._falhas_login = 0
        self._breaker_ate = 0.0                  # epoch ate quando pausar
        self._LIM_FALHAS = 3
        self._COOLDOWN = 120

    # ------------------------------------------------------- idempotencia
    # Chaves namespaced por CONTA: matricular CIC0229 do aluno A nao pode
    # bloquear o mesmo codigo do aluno B (curso homonimo, alunos diferentes).
    def _chave_conteudo(self, codigo, conta=None, aluno=None) -> str:
        # usa o aluno da TAREFA (capturado), nao self.aluno ao vivo: contas de
        # cursos diferentes tem tabelas de equivalencia diferentes, e _liberar
        # roda depois da execucao (a conta ativa pode ter mudado no meio).
        conta = conta or self.conta
        aluno = aluno or self.aluno
        return f"{conta}|{min(aluno.componente_equivalente(codigo))}"

    def _reservar(self, codigo, tarefa_id, conta=None, aluno=None) -> bool:
        if self._ja_resolvido(codigo, conta):
            return False
        k = self._chave_conteudo(codigo, conta, aluno)
        if self._claims.get(k, tarefa_id) != tarefa_id:
            return False
        self._claims[k] = tarefa_id
        return True

    def _liberar(self, codigo, conta=None, aluno=None) -> None:
        self._claims.pop(self._chave_conteudo(codigo, conta, aluno), None)

    def _ja_resolvido(self, codigo, conta=None) -> bool:
        conta = conta or self.conta
        return f"{conta}|{codigo.upper()}" in self._resolvidos

    def _marcar_resolvido(self, codigo, conta=None, aluno=None) -> None:
        conta = conta or self.conta
        aluno = aluno or self.aluno
        for c in aluno.componente_equivalente(codigo):
            self._resolvidos.add(f"{conta}|{c}")

    # ------------------------------------------------------------ infra
    async def iniciar(self):
        self._loop = asyncio.get_running_loop()
        self._rodando = True
        from turmas import fmt_periodo, periodo_da_tarefa
        for t in persistencia.listar_tarefas():
            t["conta"] = t.get("detalhe", {}).get("conta")  # restaura a conta
            # semestre e modo vivem no detalhe (é o que vai para o banco).
            # Tarefa antiga, sem o campo, era de 2026.2.
            t["periodo"] = fmt_periodo(*periodo_da_tarefa(t))
            if t.get("detalhe", {}).get("modo"):
                t["modo"] = t["detalhe"]["modo"]
            self.tarefas[t["id"]] = t
            # SEGURANCA: uma tarefa de acao interrompida por restart NUNCA e
            # re-executada sozinha — matricula e irreversivel. Ela vira
            # "interrompida" e so volta a agir se o usuario mandar de novo.
            # (Foi o que matriculou EPR0064 sem autorizacao em 13/08.)
            if t["estado"] in ("na_fila", "executando"):
                if t["tipo"] == "vigiar":
                    t["estado"] = "vigiando"
                else:
                    t["estado"] = "interrompida"
                    t["detalhe"]["motivo"] = "interrompida por reinício; refaça se quiser"
                await self._salvar(t)
        if not self.tarefas:
            await self._semear()
        for wid in range(self.n_atuadores):
            self.saude[wid] = {"estado": "ocioso", "tarefa": None, "ultima": None}
            asyncio.create_task(self._worker_atuador(wid))
        asyncio.create_task(self._laco_vigia())
        asyncio.create_task(self._laco_calendario())

    def set_atuadores(self, n: int) -> None:
        """Redimensiona o pool. So cria worker para wid que NAO esta vivo (evita
        duplicar corrotinas com o mesmo wid -> mesmo perfil -> lock do Chromium).
        Os excedentes saem sozinhos quando acordam (checam wid >= n_atuadores)."""
        n = max(1, min(6, n))
        antigo = self.n_atuadores
        self.n_atuadores = n
        for wid in range(n):
            if wid not in self._wids_vivos and self._loop:
                self.saude[wid] = {"estado": "ocioso", "tarefa": None, "ultima": None}
                self._loop.create_task(self._worker_atuador(wid))
        if n < antigo and self._loop:
            # encolhendo: tira JA os cards excedentes (nao espera o worker
            # ocioso acordar) e empurra sentinelas para acorda-los e saírem.
            for wid in range(n, antigo):
                self.saude.pop(wid, None)
                self._loop.create_task(self._emitir({"tipo": "saude_remove",
                                                     "wid": wid}))
            for _ in range(antigo - n):
                try:
                    self._fila.put_nowait("__acordar__")
                except Exception:  # noqa: BLE001
                    pass

    async def _semear(self):
        """Pre-carrega os alvos de interesse (alerta apenas, como decidido)."""
        from turmas import fmt_periodo, periodo_vigente
        vig = fmt_periodo(*await asyncio.to_thread(periodo_vigente))
        for alvo in self.aluno.interesses:
            if alvo["codigo"] in ("ENM0120", "ENM0203"):
                await self.criar_tarefa({
                    "modo": "avisar", "codigo": alvo["codigo"],
                    "turmas": [alvo["turma"]], "nota": alvo.get("nota", ""),
                    "periodo": vig})

    async def _evento(self, tarefa_id, nivel, msg):
        ev = persistencia.evento(tarefa_id, nivel, msg)
        await self._emitir({"tipo": "evento", **ev})

    def _evento_thread(self, tarefa_id, nivel, msg):
        """Versao segura para chamar de dentro do worker sincrono."""
        if self._loop:
            asyncio.run_coroutine_threadsafe(
                self._evento(tarefa_id, nivel, msg), self._loop)

    async def _salvar(self, t):
        persistencia.salvar_tarefa(t)
        await self._emitir({"tipo": "tarefa", "tarefa": t})

    # -------------------------------------------------- verificacao ao vivo
    async def _dados_publicos(self, codigo: str, turmas: list[str],
                              depto: str | None,
                              periodo: tuple[int, int] | None = None) -> dict:
        """Busca horario da turma e a expressao de pre-requisito ao vivo.

        Best-effort: se o SIGAA nao responder, devolve o que conseguiu. Quem
        decide o que fazer com falta de dado e o chamador (atendido pode
        prosseguir com aviso; automatico deve falhar fechado).
        """
        horario, pre, ok_rede = None, None, False
        if depto:
            try:
                from turmas import _buscar_uma_vez, periodo_alvo
                per = periodo or await asyncio.to_thread(periodo_alvo)
                linhas = await asyncio.to_thread(_buscar_uma_vez, depto,
                                                 "G", *per)
                ok_rede = bool(linhas)
                for r in linhas or []:
                    if r["codigo"] == codigo and r["turma"].strip() in turmas:
                        horario = r["horario"]
                        break
            except Exception:  # noqa: BLE001
                pass
        try:
            from prereq import consultar
            info = await asyncio.to_thread(consultar, codigo)
            if info:
                pre = info.get("pre")
        except Exception:  # noqa: BLE001
            pass
        return {"horario": horario, "expressao_pre": pre, "ok_rede": ok_rede}

    # ---------------------------------------------------------- tarefas
    # modo da GUI -> (tipo interno, auto)
    _MODOS = {
        "avisar": ("vigiar", False),         # monitorar e avisar
        "matricular": ("vigiar", True),      # monitorar e matricular ao abrir
        "ensaio": ("ensaio", False),         # ensaio (dry-run) agora
        "agora": ("matricular", False),      # matricular agora (uma vez)
        "trocar": ("trocar", False),         # monitorar e trocar (com guarda)
        "largar": ("largar", False),         # remover matrícula (retirada de UMA)
        "trancar": ("trancar", False),       # trancamento de disciplina
    }

    async def criar_tarefa(self, dados: dict) -> dict:
        codigo = (dados.get("codigo") or "").strip().upper()
        turmas = [str(x).strip() for x in dados.get("turmas", []) if str(x).strip()]
        modo = str(dados.get("modo") or dados.get("tipo") or "avisar").lower()
        tipo, auto = self._MODOS.get(modo, ("vigiar", False))
        # `auto` vem SO do modo — cliente nao pode forcar "avisar" a agir sozinho
        t = {"id": uuid.uuid4().hex[:10], "tipo": tipo, "modo": modo,
             "codigo": codigo, "turmas": turmas, "conta": self.conta,
             "depto": _depto_de(codigo, dados.get("depto")),
             "estado": "criada",
             "de_verdade": tipo in ("matricular", "largar", "trancar"),
             "auto": auto,
             "detalhe": {"nota": dados.get("nota", ""), "conta": self.conta,
                         "modo": modo},
             "criado": datetime.now().isoformat(timespec="seconds")}
        if tipo == "trocar":
            t["detalhe"]["larga_codigo"] = (dados.get("larga_codigo") or "").upper()
            t["detalhe"]["larga_turma"] = str(dados.get("larga_turma") or "")
        if dados.get("plano"):
            t["detalhe"]["plano"] = str(dados["plano"])[:80]   # veio do plano armado
        # semestre das turmas desta tarefa: o que a GUI mostrou ao escolher a
        # turma; sem isso, o período alvo. Remover/trancar é SEMPRE do vigente
        # (é o que você cursa) — sem rede, para não segurar o pedido. Fica
        # gravado no detalhe (vai para o banco): o vigia nunca troca de semestre.
        from turmas import (checar_semestre_de_acao, fmt_periodo, ler_periodo,
                            periodo_alvo, periodo_vigente)
        if tipo in ("largar", "trancar"):
            per = periodo_vigente(sem_rede=True)
        else:
            per = ler_periodo(dados.get("periodo")) or await asyncio.to_thread(
                periodo_alvo)
        t["periodo"] = fmt_periodo(*per)
        t["detalhe"]["periodo"] = t["periodo"]
        # SEGURANÇA: o robô matricula pela tela do SIGAA, que escolhe a turma
        # pelo NÚMERO dentro do semestre vigente. Só age (agora, ensaio, troca,
        # ou automático quando a vaga abrir) quem é do vigente confirmado.
        sem_ok, sem_motivo = (True, "")
        if tipo != "vigiar" or auto:
            sem_ok, sem_motivo = await asyncio.to_thread(
                checar_semestre_de_acao, per)

        if not codigo or not turmas:
            t["estado"] = "recusada"
            t["detalhe"]["motivo"] = "código e turma são obrigatórios"
        elif tipo == "trocar" and not t["detalhe"].get("larga_codigo"):
            t["estado"] = "recusada"
            t["detalhe"]["motivo"] = "troca exige a disciplina que você vai largar"
        elif tipo in ("ensaio", "matricular", "trocar") and not sem_ok:
            t["estado"] = "recusada"
            t["detalhe"]["motivo"] = (sem_motivo + "; para acompanhar a vaga, use "
                                      "“Monitorar e avisar”")
        elif tipo in ("largar", "trancar"):
            # remover/trancar disciplina JÁ matriculada: não há choque a checar
            # (estamos tirando, não pondo). Só avisa se derruba um co-requisito
            # que ele cursa — mas NÃO recusa (a decisão de tirar é do usuário,
            # que já confirmou na GUI).
            afet = [c for c in self.aluno.corequisitos_afetados(codigo)
                    if self.aluno.status(c)]
            if afet:
                t["detalhe"]["avisos"] = [
                    f"o SIGAA pode derrubar junto o co-requisito {', '.join(afet)}"]
        elif tipo in ("vigiar", "trocar"):
            # monitora; nao age sozinho aqui. Elegibilidade e re-checada na hora
            # de agir (no _laco_vigia), com o horario vivo.
            v = self.aluno.avaliar_alvo(codigo)
            avisos = list(v["problemas"])
            if auto and not sem_ok:
                avisos.append(f"{sem_motivo} — por enquanto só aviso; o robô passa "
                              f"a matricular sozinho quando {t['periodo']} for o "
                              f"semestre vigente")
            if avisos:
                t["detalhe"]["avisos"] = avisos
        else:
            # ensaio/matricular: buscar horario e pre-requisito AO VIVO e checar
            # de verdade antes de deixar entrar na fila (correcao do achado).
            # chegou aqui = semestre vigente confirmado: vale a grade atual
            pub = await self._dados_publicos(codigo, turmas, t["depto"], per)
            v = self.aluno.avaliar_alvo(codigo, horario=pub["horario"],
                                        expressao_pre=pub["expressao_pre"])
            if not v["ok"]:
                t["estado"] = "recusada"
                t["detalhe"]["motivo"] = "; ".join(v["problemas"])
            elif modo == "agora" and pub["horario"] is None:
                # acao imediata e irreversivel: sem confirmar o horario, RECUSA
                # (falha fechada) em vez de arriscar um choque nao detectado.
                t["estado"] = "recusada"
                t["detalhe"]["motivo"] = ("não confirmei o horário (SIGAA lento); "
                                          "tente de novo para matricular agora")
            else:
                avisos = list(v["problemas"])
                if pub["horario"] is None:
                    avisos.append("não confirmei o horário (SIGAA lento) — "
                                  "confira que não há choque")
                if avisos:
                    t["detalhe"]["avisos"] = avisos

        if t["estado"] != "recusada":
            if tipo in ("ensaio", "matricular", "largar", "trancar"):
                t["estado"] = "na_fila"
                await self._fila.put(t["id"])
            else:
                t["estado"] = "vigiando"
                if not t["depto"]:
                    t["estado"] = "recusada"
                    t["detalhe"]["motivo"] = "não sei a unidade deste código; informe o depto"

        self.tarefas[t["id"]] = t
        await self._salvar(t)
        await self._evento(t["id"], "info",
                           f"tarefa {tipo} {codigo} T{'/'.join(turmas)} → {t['estado']}"
                           + (f" ({t['detalhe'].get('motivo', '')})"
                              if t["estado"] == "recusada" else ""))
        return t

    async def executar(self, tarefa_id: str) -> bool:
        """Gatilho manual: age agora numa tarefa em 'alerta' (vaga aberta)."""
        t = self.tarefas.get(tarefa_id)
        if not t or t["estado"] != "alerta" or not t["detalhe"].get("pode_agir"):
            return False
        from turmas import checar_semestre_de_acao, periodo_da_tarefa
        ok, motivo = await asyncio.to_thread(checar_semestre_de_acao,
                                             periodo_da_tarefa(t))
        # durante a espera: cancelada, vaga fechou ou outro clique já executou.
        # Nada de await entre esta checagem e a marca 'na_fila' (atômico).
        if self.tarefas.get(tarefa_id) is not t or t["estado"] != "alerta" \
                or not t["detalhe"].get("pode_agir"):
            return False
        if not ok:
            t["detalhe"]["pode_agir"] = False
            await self._salvar(t)
            await self._evento(tarefa_id, "erro", f"não executei: {motivo}")
            return False
        t["estado"] = "na_fila"
        t["de_verdade"] = True
        await self._fila.put(tarefa_id)
        await self._salvar(t)
        await self._evento(tarefa_id, "info", "execução manual autorizada")
        return True

    async def otimizar(self, desejos: list[dict]) -> dict:
        """desejos = [{codigo, prioridade, obrigatoria, depto}]. Busca as turmas
        ao vivo e devolve a melhor grade possivel sem conflito."""
        from dominio import otimizador
        from turmas import (_buscar_uma_vez, fmt_periodo, periodo_alvo,
                            periodo_vigente)
        per = await asyncio.to_thread(periodo_alvo)
        # grade fixa = o que voce cursa AGORA; num semestre seguinte ela nao vale
        fixa = self.aluno.grade if per == await asyncio.to_thread(periodo_vigente) else {}
        cache: dict[str, list] = {}
        lista = []
        for d in desejos:
            cod = d["codigo"].upper()
            dep = _depto_de(cod, d.get("depto"))
            if dep and dep not in cache:
                try:
                    cache[dep] = await asyncio.to_thread(
                        _buscar_uma_vez, dep, "G", *per)
                except Exception:  # noqa: BLE001
                    cache[dep] = []
            cands = [otimizador.TurmaCand(
                        r["codigo"], r["turma"].strip(), r["horario"],
                        r["livres"] or 0, r["docente"][:40])
                     for r in cache.get(dep, []) if r["codigo"] == cod]
            lista.append(otimizador.Desejo(cod, int(d.get("prioridade", 1)),
                                           cands, bool(d.get("obrigatoria"))))
        r = otimizador.resolver(lista, fixa, self.aluno.horarios_proibidos)
        r["periodo"] = fmt_periodo(*per)
        await self._emitir({"tipo": "grade_otimizada", **r})
        return r

    async def trocar_conta(self, matricula: str) -> bool:
        if not credenciais.definir_ativa(matricula):
            return False
        self.conta = matricula
        self.aluno = _carregar_aluno(matricula)
        await self._evento(None, "info", f"conta ativa: {matricula}")
        await self._emitir({"tipo": "conta_trocada", "matricula": matricula})
        return True

    async def cancelar(self, tarefa_id: str) -> bool:
        t = self.tarefas.get(tarefa_id)
        if not t or t["estado"] in ("concluida", "falha", "cancelada", "recusada"):
            return False
        if t["estado"] == "executando":
            await self._evento(tarefa_id, "aviso",
                               "em execução; será interrompida na próxima fronteira segura")
        t["estado"] = "cancelada"
        await self._salvar(t)
        return True

    async def _saude_set(self, wid, estado, tarefa=None):
        self.saude[wid] = {"estado": estado, "tarefa": tarefa,
                           "ultima": datetime.now().strftime("%H:%M:%S")}
        await self._emitir({"tipo": "saude", "wid": wid, **self.saude[wid]})

    # ------------------------------------------------------- pool de atuadores
    async def _worker_atuador(self, wid: int):
        import time as _t
        self._wids_vivos.add(wid)
        while self._rodando:
            if wid >= self.n_atuadores:      # pool encolhido -> este sai
                self._wids_vivos.discard(wid)
                self.saude.pop(wid, None)
                await self._emitir({"tipo": "saude_remove", "wid": wid})
                return
            tid = await self._fila.get()
            t = self.tarefas.get(tid)
            if not t or t["estado"] != "na_fila":
                continue

            # nunca age numa tarefa de OUTRA conta que a ativa
            if t.get("conta") != self.conta:
                await self._fila.put(tid)
                await asyncio.sleep(2)
                continue

            # circuit breaker: servidor caindo em cascata -> pausa e recoloca
            if _t.time() < self._breaker_ate:
                await self._fila.put(tid)
                await self._saude_set(wid, "pausado (servidor instável)")
                await asyncio.sleep(5)
                continue

            # SEMESTRE: a tela de matrícula do SIGAA é do semestre vigente e
            # escolhe a turma pelo número. Tarefa de outro semestre (ou vigente
            # não confirmado) NUNCA chega ao navegador. Remover/trancar agem
            # sobre o que você cursa agora — não dependem disso.
            if t["tipo"] not in ("largar", "trancar"):
                from turmas import checar_semestre_de_acao, periodo_da_tarefa
                ok_sem, motivo_sem = await asyncio.to_thread(
                    checar_semestre_de_acao, periodo_da_tarefa(t))
                # durante a espera o usuário pode ter CANCELADO, ou outro atuador
                # pegou a mesma tarefa (id duplicado na fila): não sobrescreve.
                # Daqui até 'executando' não há await (atômico no event loop).
                if self.tarefas.get(tid) is not t or t["estado"] != "na_fila":
                    continue
                if not ok_sem:
                    t["detalhe"]["pode_agir"] = False
                    t["detalhe"]["motivo"] = motivo_sem
                    if t["tipo"] in ("vigiar", "trocar"):
                        t["de_verdade"] = False   # volta a só monitorar
                    t["estado"] = ("alerta" if t["tipo"] in ("vigiar", "trocar")
                                   else "falha")
                    await self._salvar(t)
                    await self._evento(t["id"], "erro",
                                       f"não agi em {t['codigo']}: {motivo_sem}")
                    continue

            # CAPTURA a conta/credenciais AGORA (no despacho). Se o operador
            # trocar de conta enquanto o atuador age, esta tarefa continua com
            # a conta certa — nunca loga com credencial de outro aluno.
            conta_t = t["conta"]
            cred_t = credenciais.obter(conta_t)
            aluno_t = self.aluno if conta_t == self.conta else _carregar_aluno(conta_t)

            # idempotencia: so UM atuador age sobre cada conteudo. Na troca,
            # reserva tambem a disciplina LARGADA (duas trocas nao podem retirar
            # a mesma disciplina em paralelo).
            larga = t["detalhe"].get("larga_codigo") if t["tipo"] == "trocar" else None
            # remover/trancar NAO passam pela reserva de dedup de matricula: estar
            # matriculado e a PRE-CONDICAO de remover, e o _ja_resolvido/claim de
            # uma matricula anterior (mesma sessao) bloquearia a remocao, engolindo-a
            # como "concluida" sem agir (falso sucesso — achado da revisao). Dupla
            # remocao e benigna (SIGAA nao faz nada em disciplina ja removida;
            # trancamento_core aborta se a tela nao bater).
            eh_remocao = t["tipo"] in ("largar", "trancar")
            if t["de_verdade"] and not eh_remocao:
                if not self._reservar(t["codigo"], tid, conta_t, aluno_t) or \
                        (larga and not self._reservar(larga, tid, conta_t, aluno_t)):
                    if self._claims.get(
                            self._chave_conteudo(t["codigo"], conta_t, aluno_t)) == tid:
                        self._liberar(t["codigo"], conta_t, aluno_t)  # desfaz parcial
                    t["estado"] = "concluida"
                    t["detalhe"]["ultimo_resultado"] = "ja_em_andamento"
                    t["detalhe"]["motivo"] = "outro atuador já cuida deste conteúdo"
                    await self._salvar(t)
                    continue

            t["estado"] = "executando"
            await self._salvar(t)
            await self._saude_set(wid, "agindo", f"{t['codigo']} T{'/'.join(t['turmas'])}")
            perfil = credenciais.perfil_navegador(conta_t).with_name(
                credenciais.perfil_navegador(conta_t).name + f"-w{wid}")
            try:
                resultado = await asyncio.to_thread(
                    self._executar_sync, dict(t), t["de_verdade"], str(perfil),
                    cred_t, aluno_t)
            except Exception as e:  # noqa: BLE001
                resultado = {"resultado": f"excecao:{type(e).__name__}"}
            r = resultado.get("resultado", "?")

            # atualiza breaker
            if r == "falha_login":
                self._falhas_login += 1
                if self._falhas_login >= self._LIM_FALHAS:
                    self._breaker_ate = _t.time() + self._COOLDOWN
                    await self._evento(None, "erro",
                                       f"muitas falhas de login → pausando "
                                       f"atuadores por {self._COOLDOWN}s")
            else:
                self._falhas_login = 0

            t["detalhe"]["ultimo_resultado"] = r
            t["estado"] = _TERMINAL.get(r, "falha")
            if t["estado"] == "falha":
                t["detalhe"]["motivo"] = r
            if t["de_verdade"] and r in ("matriculada", "ja_matriculado"):
                self._marcar_resolvido(t["codigo"], conta_t, aluno_t)
                if larga:
                    self._liberar(larga, conta_t, aluno_t)  # largada saiu
            elif t["de_verdade"] and not eh_remocao:
                self._liberar(t["codigo"], conta_t, aluno_t)  # nova tentativa
                if larga:
                    self._liberar(larga, conta_t, aluno_t)
            await self._salvar(t)
            await self._saude_set(wid, "ocioso")
            nivel = "ok" if t["estado"] == "concluida" else "erro"
            await self._evento(t["id"], nivel, f"{t['tipo']} {t['codigo']}: {r}")
            if t["de_verdade"] and r == "matriculada":
                self._notificar("Matrícula feita",
                                f"{t['codigo']} T{'/'.join(t['turmas'])} matriculada")

    def _notificar(self, titulo, texto):
        try:
            import notificador
            notificador.notificar(titulo, texto)
        except Exception:  # noqa: BLE001
            pass

    def _executar_sync(self, t: dict, de_verdade: bool, perfil: str,
                       cred: dict, aluno) -> dict:
        """Roda no thread. cred e aluno vem CAPTURADOS do despacho (nao le
        self.conta/self.aluno ao vivo — imune a troca de conta no meio)."""
        from playwright.sync_api import sync_playwright

        import bot
        from common import carregar_credenciais

        avisar = self._evento_thread

        def _log_core(niv, msg):
            # retirada_core/trancamento_core chamam log(nivel, msg) com 2 args;
            # _evento_thread espera (tarefa_id, nivel, msg). Sem este adaptador,
            # o log dentro do core estoura TypeError ANTES do clique (bug que
            # fazia "Remover matrícula" falhar com retirada_incerta).
            avisar(t["id"], niv, msg)

        cred = cred or carregar_credenciais()
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(
                user_data_dir=str(perfil), headless=True,
                viewport={"width": 1440, "height": 900},
                args=["--disable-blink-features=AutomationControlled"])
            ctx.set_default_timeout(bot.TIMEOUT_PADRAO)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()

            import re as _re
            # Aceita so o confirm() esperado da matricula. Um dialogo de AVISO
            # (choque, pre-requisito, "deseja continuar mesmo assim") NAO pode
            # ser aceito cegamente — seria pular a ultima rede do SIGAA.
            _OK = _re.compile(r"matricular-se|já foi processado|bot[aã]o\s+voltar",
                              _re.I)
            _PERIGO = _re.compile(r"choque|conflito|hor[aá]ri|pr[eé].?requisito|"
                                  r"n[aã]o\s+recomend|reprov|sem\s+vaga", _re.I)

            def _dialogo(d):
                msg = d.message or ""
                if _PERIGO.search(msg) and not _OK.search(msg):
                    avisar(t["id"], "erro",
                           f"diálogo de AVISO recusado (não pulo aviso do SIGAA): "
                           f"{msg[:80]}")
                    try:
                        d.dismiss()
                    except Exception:  # noqa: BLE001
                        pass
                    return
                avisar(t["id"], "info", f"diálogo aceito: {msg[:60]}")
                try:
                    d.accept()
                except Exception:  # noqa: BLE001
                    pass

            page.on("dialog", _dialogo)
            ctx.on("page", lambda p: p.on("dialog", _dialogo))
            try:
                avisar(t["id"], "info", "autenticando no CAS…")
                if not bot.fazer_login(page, cred):
                    return {"resultado": "falha_login"}
                avisar(t["id"], "ok", "sessão aberta")

                alvo = {"codigo": t["codigo"], "nome": t["codigo"],
                        "turmas": t["turmas"]}

                def _matricular(a):
                    res = "tela_indisponivel"
                    for tent in range(1, 5):
                        if self.tarefas.get(t["id"], {}).get("estado") == "cancelada":
                            return "cancelada"
                        if not bot.abrir_tela_matricula(page):
                            avisar(t["id"], "aviso",
                                   f"tela indisponível ({tent}/4), insistindo…")
                            time.sleep(3)
                            continue
                        bot.seguir_avisos_matricula(page)
                        res = bot.matricular_disciplina(page, a, cred, de_verdade)
                        if res in _TERMINAL or res == "confirmacao_nao_enviada":
                            break
                        avisar(t["id"], "aviso", f"{res} ({tent}/4), repetindo…")
                        time.sleep(2)
                    return res

                # LARGAR: remove a matrícula de UMA disciplina (retirada).
                # Reusa o core validado ao vivo (EPR0064). Irreversível.
                if t["tipo"] == "largar":
                    if not de_verdade:   # defesa em profundidade
                        return {"resultado": "largar_exige_de_verdade"}
                    if self.tarefas.get(t["id"], {}).get("estado") == "cancelada":
                        return {"resultado": "cancelada"}
                    import retirada_core
                    lt = t["turmas"][0] if t["turmas"] else ""
                    avisar(t["id"], "aviso", f"removendo matrícula de {t['codigo']} T{lt}…")
                    try:
                        rr = retirada_core.retirar(page, t["codigo"], lt, cred, _log_core)
                    except Exception as e:  # noqa: BLE001
                        avisar(t["id"], "erro", f"exceção na retirada: {type(e).__name__}")
                        rr = "incerta"
                    if rr == "incerta":
                        self._notificar(
                            "Retirada — estado incerto",
                            f"a retirada de {t['codigo']} pode ter saído mas não "
                            f"confirmei. Confira {t['codigo']} no SIGAA JÁ.")
                    elif rr == "ja_retirada_antes":
                        avisar(t["id"], "erro",
                               f"{t['codigo']}: o SIGAA só permite UMA retirada da "
                               f"mesma turma pelo portal — já foi retirada uma vez "
                               f"neste período. Use trancamento (meio do semestre) "
                               f"ou fale com a coordenação.")
                        self._notificar(
                            "Não dá para retirar pelo bot",
                            f"{t['codigo']} já teve a única retirada permitida neste "
                            f"período; o SIGAA bloqueia a segunda pelo portal.")
                    return {"resultado": "retirada" if rr == "retirada"
                            else f"retirada_{rr}"}

                # TRANCAR: trancamento de disciplina. Core fail-closed; NÃO foi
                # validado numa tela real (a retirada foi), então em qualquer
                # divergência do DOM ele ABORTA sem clicar nada irreversível.
                # Fora do período, a tela não existe → "indisponivel".
                if t["tipo"] == "trancar":
                    if not de_verdade:   # defesa em profundidade
                        return {"resultado": "trancar_exige_de_verdade"}
                    if self.tarefas.get(t["id"], {}).get("estado") == "cancelada":
                        return {"resultado": "cancelada"}
                    import trancamento_core
                    tt = t["turmas"][0] if t["turmas"] else ""
                    avisar(t["id"], "aviso", f"solicitando trancamento de {t['codigo']} T{tt}…")
                    try:
                        rr = trancamento_core.trancar(page, t["codigo"], tt, cred, _log_core)
                    except Exception as e:  # noqa: BLE001
                        avisar(t["id"], "erro", f"exceção no trancamento: {type(e).__name__}")
                        rr = "incerta"
                    if rr == "incerta":
                        self._notificar(
                            "Trancamento — estado incerto",
                            f"o trancamento de {t['codigo']} pode ter saído mas não "
                            f"confirmei. Confira no SIGAA JÁ.")
                    return {"resultado": "trancada" if rr == "trancada"
                            else f"tranca_{rr}"}

                # TROCA: retira a antiga e entao entra na nova, com rede de
                # seguranca (se a nova falhar, reinscreve a antiga).
                if t["tipo"] == "trocar":
                    if not de_verdade:   # defesa em profundidade: nunca retira em ensaio
                        return {"resultado": "troca_exige_de_verdade"}
                    import retirada_core
                    larga = t["detalhe"]["larga_codigo"]
                    lt = t["detalhe"]["larga_turma"]
                    # cancelamento ANTES de qualquer coisa irreversivel
                    if self.tarefas.get(t["id"], {}).get("estado") == "cancelada":
                        return {"resultado": "cancelada"}
                    # guarda BIDIRECIONAL: retirar `larga` derrubaria algum
                    # correquisito matriculado? (ex.: largar CIC0229 derruba o
                    # Lab CIC0231). Se sim, recusa — faz na mao.
                    afet = [c for c in aluno.corequisitos_afetados(larga)
                            if aluno.status(c)]
                    if afet:
                        avisar(t["id"], "erro",
                               f"NÃO troco: retirar {larga} derrubaria "
                               f"{', '.join(afet)} (correquisito). Faça manualmente.")
                        return {"resultado": "troca_com_correquisito"}
                    avisar(t["id"], "aviso", f"retirando {larga} T{lt}…")
                    try:
                        rr = retirada_core.retirar(page, larga, lt, cred, _log_core)
                    except Exception as e:  # noqa: BLE001
                        rr = "incerta"
                        avisar(t["id"], "erro", f"exceção na retirada: {type(e).__name__}")
                    if rr == "incerta":
                        self._notificar(
                            "TROCA — estado incerto",
                            f"a retirada de {larga} pode ter saído mas não confirmei. "
                            f"NÃO reinscrevi às cegas. Confira {larga} no SIGAA JÁ.")
                        return {"resultado": "retirada_incerta"}
                    if rr != "retirada":
                        return {"resultado": f"retirada_{rr}"}   # não saiu; sem risco
                    avisar(t["id"], "ok", f"{larga} retirada; entrando na nova")
                    # nova + rollback, TUDO protegido contra exceção do Playwright
                    try:
                        r = _matricular(alvo)
                    except Exception as e:  # noqa: BLE001
                        r = f"excecao:{type(e).__name__}"
                    if r not in ("matriculada", "ja_matriculado"):
                        avisar(t["id"], "erro",
                               f"a nova FALHOU ({r}) — reinscrevendo {larga}")
                        try:
                            volta = _matricular({"codigo": larga, "nome": larga,
                                                 "turmas": [lt]})
                        except Exception as e:  # noqa: BLE001
                            volta = f"excecao:{type(e).__name__}"
                        self._notificar(
                            "Troca falhou",
                            f"{t['codigo']} não entrou; {larga} "
                            + ("restaurada" if volta in ("matriculada", "ja_matriculado")
                               else f"NÃO restaurada ({volta}) — verifique JÁ"))
                        return {"resultado": f"troca_falhou_nova_{r}"}
                    return {"resultado": r}

                return {"resultado": _matricular(alvo)}
            finally:
                try:
                    ctx.close()
                except Exception:  # noqa: BLE001
                    pass

    # -------------------------------------------------------- sentinela
    async def _laco_vigia(self):
        from turmas import (_buscar_uma_vez, checar_semestre_de_acao,
                            periodo_da_tarefa)
        while self._rodando:
            # SO vigia/age em tarefas da conta ATIVA — nunca matricular o aluno
            # errado porque o operador trocou de conta no meio.
            vigiadas = [t for t in self.tarefas.values()
                        if t["estado"] in ("vigiando", "alerta")
                        and t.get("conta") == self.conta]
            # uma leitura por (unidade, período): cada tarefa olha o semestre
            # em que foi criada — nunca a turma de mesmo número de outro semestre
            por_depto: dict[tuple, list[dict]] = {}
            for t in vigiadas:
                if t["depto"]:
                    por_depto.setdefault((t["depto"], periodo_da_tarefa(t)),
                                         []).append(t)
            for (dep, per), lista in por_depto.items():
                try:
                    linhas = await asyncio.to_thread(
                        _buscar_uma_vez, dep, "G", *per)
                except Exception:  # noqa: BLE001
                    continue
                for t in lista:
                    for r in linhas or []:
                        if r["codigo"] != t["codigo"] or \
                                r["turma"].strip() not in t["turmas"]:
                            continue
                        livres = r["livres"] or 0
                        t["detalhe"].update(
                            vagas=livres, ocupadas=r["ocupadas"],
                            ofertadas=r["ofertadas"], horario=r["horario"][:40],
                            docente=r["docente"][:40],
                            checado=datetime.now().strftime("%H:%M:%S"))
                        await self._emitir({"tipo": "vagas",
                                            "codigo": t["codigo"],
                                            "turma": r["turma"].strip(),
                                            "livres": livres})
                        # automática bloqueada (semestre ainda não vigente,
                        # confirmação falhou, choque...) é REAVALIADA a cada
                        # ciclo enquanto houver vaga: passa a agir quando o
                        # bloqueio some, sem repetir o alerta/notificação.
                        reavaliar = (t["estado"] == "alerta" and t["auto"]
                                     and not t["detalhe"].get("pode_agir"))
                        if livres > 0 and (t["estado"] == "vigiando" or reavaliar):
                            nova = t["estado"] == "vigiando"
                            t["estado"] = "alerta"
                            # na troca, ignora a disciplina que sera largada ao
                            # checar choque (ela vai sair da grade).
                            ign = None
                            if t["tipo"] == "trocar":
                                ign = {t["detalhe"].get("larga_codigo", "")}
                            # só age quem é do semestre vigente CONFIRMADO
                            # (falha de rede = não age). Em outro semestre a
                            # grade atual não vale para o choque.
                            try:
                                sem_ok, sem_motivo = await asyncio.to_thread(
                                    checar_semestre_de_acao, per)
                            except Exception:  # noqa: BLE001
                                sem_ok, sem_motivo = False, "semestre não confirmado"
                            # cancelada (ou removida) durante a espera: larga
                            if self.tarefas.get(t["id"]) is not t or \
                                    t["estado"] != "alerta":
                                continue
                            v = self.aluno.avaliar_alvo(t["codigo"],
                                                        horario=r["horario"],
                                                        ignorar=ign,
                                                        outro_semestre=not sem_ok)
                            probl = list(v["problemas"])
                            if not sem_ok:
                                probl.append(sem_motivo)
                            if self._ja_resolvido(t["codigo"]):
                                probl.append("já matriculado no equivalente")
                            plano = ""
                            if t["tipo"] == "trocar":
                                plano = (f" → trocar: larga "
                                         f"{t['detalhe'].get('larga_codigo')} "
                                         f"T{t['detalhe'].get('larga_turma')}, "
                                         f"entra {t['codigo']} T{r['turma'].strip()}")
                            if nova:
                                await self._evento(
                                    t["id"], "alerta",
                                    f"VAGA ABRIU: {t['codigo']} T{r['turma'].strip()} "
                                    f"({livres} livre(s)){plano}"
                                    + (f" — mas {', '.join(probl)}" if probl else ""))
                                self._notificar(
                                    "Vaga aberta!",
                                    f"{t['codigo']} T{r['turma'].strip()}: {livres} vaga(s)"
                                    + (" — clique em executar" if not probl else ""))
                            if probl:
                                t["detalhe"]["bloqueio"] = "; ".join(probl)
                            else:
                                t["detalhe"].pop("bloqueio", None)
                            t["detalhe"]["pode_agir"] = not probl
                            # automatico so age com tudo limpo (falha fechada).
                            # Troca autonoma exige auto explicito (e destrutiva).
                            # Recheca o estado: os awaits acima podem ter visto
                            # um cancelamento. Sem await até a marca 'na_fila'.
                            if t["auto"] and not probl and t["estado"] == "alerta" \
                                    and self.tarefas.get(t["id"]) is t:
                                t["estado"] = "na_fila"
                                t["de_verdade"] = True
                                await self._fila.put(t["id"])
                                await self._evento(t["id"], "info",
                                                   "auto ligado → agindo")
                        elif livres == 0 and t["estado"] == "alerta":
                            t["estado"] = "vigiando"
                            await self._evento(t["id"], "aviso",
                                               f"vaga de {t['codigo']} fechou")
                        await self._salvar(t)
            # dorme ate o proximo ciclo OU ate alguem pedir "Atualizar agora"
            try:
                await asyncio.wait_for(self._acordar_vigia.wait(),
                                       timeout=self._intervalo_vigia)
            except asyncio.TimeoutError:
                pass
            self._acordar_vigia.clear()

    async def verificar_agora(self) -> None:
        """Botao Atualizar: força o vigia a rodar uma passada AGORA (checar
        vagas de todas as tarefas vigiadas), sem esperar o ciclo de 90s. Se
        alguma tarefa 'auto' tiver vaga limpa, ela age nesta passada."""
        await self._evento(None, "info", "atualização manual → verificando vagas agora")
        self._acordar_vigia.set()

    # ------------------------------------------------------- calendário
    _ESTADO_CAL = RAIZ / "dados" / "calendario_estado.json"
    _CHECAR_SAA_S = 24 * 3600

    def _ler_estado_cal(self) -> dict:
        import json
        try:
            d = json.loads(self._ESTADO_CAL.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return d if isinstance(d, dict) else {}

    def _gravar_estado_cal(self, est: dict) -> None:
        import json
        self._ESTADO_CAL.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._ESTADO_CAL.with_suffix(".tmp")
        tmp.write_text(json.dumps(est, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self._ESTADO_CAL)

    async def _laco_calendario(self):
        """A cada minuto: alertas de prazo (e, no futuro, o plano armado).
        Uma vez por dia: confere na SAA se saiu calendário novo."""
        while self._rodando:
            try:
                await self._tick_calendario(datetime.now())
            except Exception as e:  # noqa: BLE001
                await self._evento(None, "erro", f"calendário: {type(e).__name__}: {e}")
            await asyncio.sleep(60)

    async def _tick_calendario(self, agora: datetime, checar_saa: bool = True):
        import calendario
        est = self._ler_estado_cal()
        enviados = set(est.get("enviados", []))
        novos = []
        for a in calendario.alertas_devidos(agora, enviados):
            tit, txt = calendario.texto_alerta(a)
            extra = self._resumo_plano_alerta(a)
            if extra:
                txt += " " + extra
            self._notificar(tit, txt)
            await self._evento(None, "alerta", f"📅 {tit} — {txt}")
            await self._emitir({"tipo": "alerta_prazo", "titulo": tit, "texto": txt})
            novos += [a["chave"], *a["calar"]]
        if novos:
            # guarda só as chaves de janelas recentes (o arquivo não cresce sem fim)
            enviados |= set(novos)

            def _ano(k: str) -> str:                # chave: per|tipo|inicio|qual
                p = k.split("|")
                return p[2][:4] if len(p) > 2 else "9999"
            est["enviados"] = sorted(k for k in enviados if _ano(k) >= str(agora.year - 1))
            self._gravar_estado_cal(est)
            await self._emitir({"tipo": "calendario", "situacao": calendario.situacao()})
        await self._plano_armado(agora)
        est = self._ler_estado_cal()
        ult = est.get("ultima_checagem_saa")
        try:
            desde = (agora - datetime.fromisoformat(ult)).total_seconds() if ult else None
        except (TypeError, ValueError):
            desde = None
        if checar_saa and (desde is None or desde >= self._CHECAR_SAA_S):
            # marca antes (não repete a cada minuto se travar); se falhar, a
            # próxima tentativa é em 1 h, não em 24 h
            est["ultima_checagem_saa"] = agora.isoformat(timespec="seconds")
            self._gravar_estado_cal(est)
            if await self.atualizar_calendario(manual=False) is None:
                est = self._ler_estado_cal()
                est["ultima_checagem_saa"] = (agora - timedelta(seconds=self._CHECAR_SAA_S - 3600)
                                              ).isoformat(timespec="seconds")
                self._gravar_estado_cal(est)

    def _resumo_plano_alerta(self, a: dict) -> str:
        """Nas janelas de matrícula, o alerta já traz o seu plano."""
        import calendario
        j = a["janela"]
        if j["tipo"] not in calendario.MATRICULA and j["tipo"] not in calendario.PONTUAIS:
            return ""
        try:
            import planejamento
            txt = planejamento.resumo_para_alerta(j["periodo"])
            arm = planejamento.armado_de(j["periodo"])
        except Exception:  # noqa: BLE001
            return ""
        if j["tipo"] == "extraordinaria":
            txt += (" O robô vai executar o plano armado na abertura." if arm
                    else " Nenhum plano armado: o robô só avisa.")
        elif j["tipo"] in ("solicitacao", "rematricula") and txt:
            txt += " Peça essas turmas no SIGAA (Ensino > Matrícula on-line)."
        elif j["tipo"] in calendario.PONTUAIS and txt:
            txt += " Depois clique ⟳ no robô para ele ler sua matrícula."
        return txt

    # ------------------------------------------------- plano armado (extraordinária)
    _RETRY_SYNC_S = (120, 900)      # nova tentativa de ler a matrícula: 2 min; após 15 falhas, 15 min

    async def _plano_armado(self, agora: datetime) -> None:
        """Na abertura da extraordinária, executa o plano ARMADO do mesmo período e
        da MESMA conta que o armou: lê a matrícula real no SIGAA e cria 'monitorar e
        matricular' para cada matéria que você ainda não tem, com as turmas reserva
        na ordem. Sem conseguir ler a matrícula, NÃO age (tenta de novo depois).
        Uma vez só por plano armado. Quando a janela fecha, cancela o que sobrou."""
        import calendario
        import planejamento
        from dominio import horarios
        est = self._ler_estado_cal()
        execs = est.setdefault("executados", {})
        if not isinstance(execs, dict):
            execs = est["executados"] = {}
        # janela fechou: o que sobrou do plano para de vigiar
        for chave, info in list(execs.items()):
            try:
                fechou = not info.get("encerrado") and datetime.fromisoformat(info["fim"]) <= agora
            except (AttributeError, KeyError, TypeError, ValueError):
                continue                    # entrada malformada: não trava o resto
            if not fechou:
                continue
            for tid in info.get("tarefas", []):
                t = self.tarefas.get(tid)
                if t and t["estado"] in ("vigiando", "alerta"):
                    await self.cancelar(tid)
            info["encerrado"] = True
            self._gravar_estado_cal(est)
            await self._evento(None, "info", f"extraordinária fechou: plano {chave} encerrado")

        j = calendario.janela_aberta("extraordinaria", agora=agora)
        if not j:
            return
        per = j["periodo"]
        arm = planejamento.armado_de(per)
        if not arm or arm.get("periodo") != per:
            return
        chave = f"{per}|{arm.get('nome')}|{arm.get('armado_em')}"
        # registro duplo (estado do calendário + o próprio plano): apagar um dos
        # arquivos não faz o plano rodar de novo
        if chave in execs or arm.get("executado") == chave:
            return
        avisados = est.setdefault("enviados", [])

        async def avisar_uma_vez(k: str, titulo: str, msg: str) -> None:
            if k in avisados:
                return
            avisados.append(k)
            self._gravar_estado_cal(est)
            self._notificar(titulo, msg)
            await self._evento(None, "alerta", msg)

        if arm.get("conta") != self.conta:
            await avisar_uma_vez(
                f"outraconta|{chave}|{self.conta}", "Plano não executado",
                f"O plano {arm.get('nome')} de {per} foi armado em outra conta; a conta ativa "
                f"agora é outra — o robô NÃO agiu. Volte para a conta que armou, ou arme de novo.")
            return
        cal = calendario.carregar(per) or {}
        if not cal.get("conferido"):
            await avisar_uma_vez(
                f"naoconferido|{per}", "Plano não executado",
                f"Plano {arm.get('nome')} armado, mas as datas de {per} não foram "
                f"conferidas na Config — o robô NÃO agiu.")
            return
        # sem a matrícula real, as checagens ("já tem", choque com o que você já
        # pegou) ficariam com dados velhos: não age, tenta de novo daqui a pouco
        tent = est.setdefault("tentativas_plano", {}).setdefault(chave, {"n": 0})
        if tent.get("ultima"):
            try:
                espera = self._RETRY_SYNC_S[0 if tent["n"] < 15 else 1]
                if (agora - datetime.fromisoformat(tent["ultima"])).total_seconds() < espera:
                    return
            except (TypeError, ValueError):
                pass
        try:
            # só o atestado: na abertura cada segundo conta, e as notas não mudam
            # o que o plano precisa (o que você já tem e os choques)
            sync = await self.sincronizar_matricula(notas=False)
        except Exception as e:  # noqa: BLE001
            sync = {"ok": False, "erro": type(e).__name__}
        if not (isinstance(sync, dict) and sync.get("ok")):
            est = self._ler_estado_cal()    # o sync pode ter levado minutos
            tent = est.setdefault("tentativas_plano", {}).setdefault(chave, {"n": 0})
            tent["n"] = tent.get("n", 0) + 1
            tent["ultima"] = agora.isoformat(timespec="seconds")
            self._gravar_estado_cal(est)
            erro = (sync or {}).get("erro", "?") if isinstance(sync, dict) else "?"
            await self._evento(None, "aviso", f"plano {arm.get('nome')}: não consegui ler sua "
                                              f"matrícula no SIGAA ({erro}); tento de novo")
            if tent["n"] in (1, 5, 15) or tent["n"] % 30 == 0:
                self._notificar("Plano ainda não executado",
                                f"A extraordinária de {per} abriu, mas não consegui ler sua matrícula "
                                f"no SIGAA ({erro}). Vou tentando sozinho; se puder, matricule à mão.")
            return
        est = self._ler_estado_cal()
        execs = est.setdefault("executados", {})
        if chave in execs:
            return
        # marca ANTES de criar as automações: um plano armado nunca roda duas vezes
        execs[chave] = {"fim": j["fim"], "tarefas": [], "inicio": agora.isoformat(timespec="seconds")}
        self._gravar_estado_cal(est)
        try:
            planejamento.marcar_executado(per, chave)
        except Exception:  # noqa: BLE001
            pass
        await self._evento(None, "alerta", f"extraordinária {per} aberta → executando o plano {arm.get('nome')}")
        criadas, puladas = [], []
        ativas = {(t["codigo"], t.get("periodo")) for t in self.tarefas.values()
                  if t["estado"] in ("vigiando", "alerta", "na_fila", "executando")
                  and t.get("conta") == self.conta}
        for it in arm.get("itens", []):
            cod = str((it or {}).get("codigo") or "?")
            try:
                st = self.aluno.status(cod)
                if st:
                    puladas.append(f"{cod} (já {st})")
                    continue
                if (cod, per) in ativas:
                    puladas.append(f"{cod} (já há automação)")
                    continue
                grade = self.aluno.grade
                turmas = [tn for tn in it.get("turmas", [])
                          if not horarios.contra_grade(it.get("horarios", {}).get(tn, ""), grade)]
                if not turmas:
                    puladas.append(f"{cod} (todas as turmas chocam com sua matrícula)")
                    continue
                t = await self.criar_tarefa({"modo": "matricular", "codigo": cod, "turmas": turmas,
                                             "periodo": per, "plano": chave,
                                             "nota": f"plano {arm.get('nome')}"})
            except Exception as e:  # noqa: BLE001  (uma matéria com problema não derruba as outras)
                puladas.append(f"{cod} (erro: {type(e).__name__})")
                continue
            if t["estado"] != "recusada":
                criadas.append(f"{cod} T{'/'.join(turmas)}")
                execs[chave]["tarefas"].append(t["id"])
                self._gravar_estado_cal(est)        # já registra: a limpeza no fim da janela a acha
            else:
                puladas.append(f"{cod} ({t['detalhe'].get('motivo', 'recusada')})")
        self._gravar_estado_cal(est)
        self._acordar_vigia.set()
        msg = ("criei: " + (", ".join(criadas) or "nada")
               + (" · pulei: " + "; ".join(puladas) if puladas else ""))
        self._notificar(f"Plano {arm.get('nome')} em execução", msg)
        await self._evento(None, "ok" if criadas else "aviso", f"plano {arm.get('nome')}: {msg}")

    async def atualizar_calendario(self, manual: bool = True) -> list[dict] | None:
        """Confere a página da SAA; importa calendário novo e avisa.
        None = não consegui consultar (rede/SAA fora)."""
        import calendario
        import calendario_saa
        try:
            mud = await asyncio.to_thread(calendario_saa.atualizar)
        except Exception as e:  # noqa: BLE001
            if manual:
                await self._evento(None, "erro",
                                   f"não consegui ler o calendário da SAA: {type(e).__name__}")
            return None
        for m in mud:
            if m["mudou"]:
                tit = (f"Calendário {m['periodo']} publicado" if m["novo"]
                       else f"Calendário {m['periodo']} mudou")
                txt = "A SAA publicou datas novas de matrícula. Confira na aba Config do robô."
                if m["problemas"]:
                    txt += " Atenção: " + "; ".join(m["problemas"][:3])
                self._notificar(tit, txt)
                await self._evento(None, "alerta", f"📅 {tit} — {txt}")
        if manual and not any(m["mudou"] for m in mud):
            await self._evento(None, "info", "calendário da SAA: nada novo")
        await self._emitir({"tipo": "calendario", "situacao": calendario.situacao()})
        return mud

    async def sincronizar_matricula(self, notas: bool = True) -> dict:
        """Le a matricula REAL do SIGAA (Atestado de Matricula) e atualiza o
        `cursando` do aluno ATIVO, recarregando-o em memoria. Assim a agenda
        reflete o que esta de fato matriculado (inclusive mudancas feitas na mao
        no SIGAA). Com `notas`, le tambem "Consultar Minhas Notas" e lanca nas
        `aprovadas` o que o SIGAA ja deu como aprovado (o atestado so lista o
        que segue MATRICULADO: sem isso, materia aprovada sumia do app).
        Nao lanca — devolve {ok:bool, ..., notas:{...}}; ok = atestado lido."""
        if getattr(self, "_sincronizando", False):
            return {"ok": False, "erro": "sincronizacao_em_andamento"}
        self._sincronizando = True
        try:
            return await self._sincronizar_matricula_impl(notas)
        finally:
            self._sincronizando = False

    async def _sincronizar_matricula_impl(self, notas: bool = True) -> dict:
        conta = self.conta
        cred = credenciais.obter(conta)
        if not cred.get("SIGAA_USER") or not cred.get("SIGAA_PASS"):
            await self._evento(None, "aviso",
                               "sem credenciais desta conta — não leio a matrícula")
            return {"ok": False, "erro": "sem_credenciais"}
        dpath = credenciais.dados_aluno_path(conta)
        if not dpath:
            await self._evento(None, "aviso",
                               "conta sem arquivo acadêmico — não sincronizo")
            return {"ok": False, "erro": "sem_dados"}
        perfil = credenciais.perfil_navegador(conta).with_name(
            credenciais.perfil_navegador(conta).name + "-sync")
        await self._evento(None, "info", "lendo sua matrícula real no SIGAA…")
        try:
            res = await asyncio.to_thread(self._sync_matricula_sync,
                                          str(perfil), cred, str(dpath), notas)
        except Exception as e:  # noqa: BLE001
            await self._evento(None, "erro",
                               f"sincronização falhou: {type(e).__name__}")
            return {"ok": False, "erro": type(e).__name__}
        rn = res.get("notas") if isinstance(res.get("notas"), dict) else None
        if res.get("ok") or (rn and rn.get("ok") and rn.get("mudou")):
            self.aluno = _carregar_aluno(conta)      # recarrega com cursando/aprovadas novos
        if res.get("ok"):
            r = res.get("resumo", {})
            if r.get("mudou"):
                add = ", ".join(r.get("adicionadas") or []) or "nada"
                rem = ", ".join(r.get("removidas") or []) or "nada"
                await self._evento(None, "ok",
                                   f"matrícula sincronizada: entrou [{add}], saiu [{rem}]")
                self._notificar("Matrícula sincronizada",
                                f"agenda atualizada pelo SIGAA (+{add} / −{rem})")
            else:
                await self._evento(None, "info", "matrícula já estava em dia")
        else:
            await self._evento(None, "erro",
                               f"não sincronizei a matrícula ({res.get('erro', '?')})")
        if rn:
            await self._relatar_notas(rn, atestado_ok=bool(res.get("ok")))
        return res

    async def _relatar_notas(self, rn: dict, atestado_ok: bool) -> None:
        if not rn.get("ok"):
            await self._evento(None, "aviso",
                               f"não li suas notas no SIGAA ({rn.get('erro', '?')}) — "
                               "aprovações novas não foram lançadas")
            return
        novas, sai = rn.get("novas_aprovadas") or [], rn.get("saem_do_cursando") or []
        if novas or sai:
            partes = []
            if novas:
                partes.append("entrou nas aprovadas: " + ", ".join(novas))
            if sai:
                partes.append("saiu do em curso (já aprovada): " + ", ".join(sai))
            await self._evento(None, "ok", "Minhas Notas do SIGAA: " + "; ".join(partes))
            if novas:
                self._notificar("Aprovação lançada",
                                f"{', '.join(novas)} entrou nas suas aprovadas "
                                "(Minhas Notas do SIGAA)")
        # com o atestado lido, o `cursando` já é o real; sem ele, pode ter ficado
        # matéria que o SIGAA já fechou com reprovação/trancamento: só avisa
        if not atestado_ok and rn.get("resultado_final_em_curso"):
            lst = ", ".join(f"{x.get('codigo')} ({x.get('situacao')})"
                            for x in rn["resultado_final_em_curso"])
            await self._evento(None, "aviso",
                               f"ainda em curso no app, mas já com resultado no SIGAA: {lst} "
                               "— não tirei sozinho; clique Atualizar de novo mais tarde")

    def _sync_matricula_sync(self, perfil, cred, dados_path, notas=True):
        """Roda no thread: login + ler atestado (e notas) + gravar."""
        from playwright.sync_api import sync_playwright

        import bot
        import matricula_sync
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(
                user_data_dir=perfil, headless=True,
                viewport={"width": 1440, "height": 900},
                args=["--disable-blink-features=AutomationControlled"])
            ctx.set_default_timeout(bot.TIMEOUT_PADRAO)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.on("dialog", lambda d: d.accept())   # atestado é só leitura
            try:
                if not bot.fazer_login(page, cred):
                    return {"ok": False, "erro": "falha_login"}
                return matricula_sync.sincronizar(page, dados_path, notas=notas)
            except Exception as e:  # noqa: BLE001
                return {"ok": False, "erro": f"{type(e).__name__}: {e}"}
            finally:
                try:
                    ctx.close()
                except Exception:  # noqa: BLE001
                    pass
