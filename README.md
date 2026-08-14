# Robô de Matrícula — SIGAA/UnB

App **local** que ajuda na matrícula do SIGAA/UnB: monitora vagas, matricula,
troca, remove/tranca disciplina, monta a agenda semanal a partir do seu Atestado
de Matrícula e gera o **fluxograma (grafo curricular) de qualquer curso da UnB**
lendo a estrutura curricular pública. Interface gráfica; roda em `127.0.0.1`.

📖 **[Guia de uso completo, função por função → GUIA.md](GUIA.md)**

> ⚠️ **Cada aluno roda na própria máquina, sob a própria responsabilidade.** As
> credenciais ficam **só no seu computador** (cofre do Windows / keyring, ou um
> `.env` local que nunca é versionado). O robô só faz o que você faria à mão — e
> é "educado" com o servidor da UnB (backoff/circuit breaker). Automatizar acesso
> pode conflitar com as normas de uso dos sistemas; a decisão é sua.

## Instalação (Windows)

Precisa de [Python 3.11+](https://www.python.org/downloads/) (marque *"Add to
PATH"* na instalação).

```bat
git clone https://github.com/Mariobsb/matricula-unb.git
cd matricula-unb
setup.bat
```

`setup.bat` cria o ambiente, instala as dependências e baixa o navegador do
Playwright. Depois, para rodar:

```bat
iniciar.bat
```

Na primeira vez, cadastre sua conta pelo botão **🔒 Contas** (guarda no cofre do
Windows, nunca em texto puro). Não precisa preencher nada à mão: o botão
**Atualizar** lê sua matrícula real do SIGAA e monta a agenda.

## Executável único (.exe) — experimental

Quem não quer instalar Python pode baixar o `.exe` da última versão em
**[Releases](../../releases)** (gerado pela Action `build-exe`). É **experimental**
(PyInstaller + Playwright é sensível, e em *onefile* a persistência é limitada) —
a rota totalmente suportada é `clone + setup.bat`. Para gerar um novo: crie uma
tag `vX.Y` e dê push, ou rode a workflow *build-exe* manualmente na aba Actions.

## Configuração sem interface (opcional)

Dá para usar um `.env` local em vez do cofre: copie `\.env.exemplo` para `.env` e
preencha **você mesmo**. Os dados acadêmicos ficam em `dados/dados_aluno.json`
(há um `dados/dados_aluno.exemplo.json` em branco) — mas o mais fácil é deixar o
botão **Atualizar** preencher sozinho.

---

<details>
<summary>📜 Histórico: plano da matrícula extraordinária (fase inicial do projeto)</summary>

# Matrícula Extraordinária UnB — plano de ataque

**Hoje, 07/08/2026, às 10h00.** Janela vai até 23h59 de 14/08 (fonte: calendário
oficial da SAA, `2026_2_Calend_Mat_Grad_25_06_2026.pdf`). Caminho no sistema:

> SIGAA → Portal do Discente → Ensino → Matrícula on-line → **Realizar Matrícula Extraordinária**

Nesta etapa **não há processamento nem critério de prioridade**: a vaga é de quem
chega primeiro. Ganha quem estiver preparado, não quem clicar mais rápido.

---

## A ideia central

O gargalo das 10h **não é a matrícula — é o login.** Trinta mil pessoas batem no
CAS no mesmo segundo. Quem já está logado e com a sessão quente pula a pior fila.

Isso não é palpite: a própria UnB [descreve a arquitetura de 2026](https://noticias.unb.br/ensino/8403-unb-aprimora-sigaa-e-garante-matricula-sem-intercorrencias-para-36-mil-estudantes)
como separando usuários **já autenticados** dos que ainda tentam entrar — os
logados não sofrem com o volume de novos acessos. Logar cedo e manter vivo vale
mais que qualquer truque de código.

Por isso a ordem de importância é esta, e o bot é só o item 4:

| # | Medida | Ganho |
|---|--------|-------|
| 1 | **Resolver o questionário de avaliação pendente** (veja abaixo) | Decisivo — sem isso nada funciona |
| 2 | **Estar logado desde 9h30**, com a sessão viva | Enorme — pula a fila do CAS |
| 3 | **Saber os códigos exatos** das turmas de antemão | Enorme — zero navegação às 10h |
| 4 | Bot dispara no segundo certo e insiste sozinho em cima do erro | Grande |
| 5 | Relógio do **servidor**, não o do seu PC | Médio |
| 6 | Uma sessão só, rede estável, 4G de reserva | Médio |
| 7 | Monitor de vagas para os 7 dias seguintes | Rede de segurança |

### ⚠️ O questionário de avaliação institucional

Se você tem avaliação institucional pendente, o SIGAA **intercepta sua navegação
e te joga em `questionarios.jsf`** em vez da tela de matrícula — silenciosamente,
sem mensagem de erro. Descobrir isso às 10h00 custa a vaga.

O bot faz essa checagem logo depois do login e para com aviso em vermelho se
encontrar. **Rode o ensaio hoje e resolva se aparecer.**

---

## Preparação (faça agora, leva ~10 min)

### 1. Descubra suas turmas alvo

A consulta pública mostra **vagas ofertadas e ocupadas** sem precisar de login:

```bash
python turmas.py --listar-deptos
```

```bash
python turmas.py --depto 508 --filtro CIC --livres
```

`--livres` já filtra o que tem vaga sobrando. Anote `código` + `turma`
(ex.: `CIC0004` turma `08`).

### 2. Preencha a configuração

```bash
copy config.example.json config.json
```

Edite `config.json` e ponha suas turmas **em ordem de prioridade**.

### 3. Preencha as credenciais

```bash
copy .env.example .env
```

Abra o `.env` e digite **você mesmo** login, senha, CPF e data de nascimento.
Esse arquivo fica só na sua máquina e está no `.gitignore`. Eu não vejo nem
digito sua senha em lugar nenhum — o script lê o arquivo em tempo de execução.

> Preencha **CPF e data de nascimento**: a tela de confirmação pede senha e,
> dependendo do caso, um ou outro. O bot detecta qual apareceu, mas só se você
> tiver dado os dois.

> Se preferir não guardar a senha em disco, deixe em branco: o bot abre o
> navegador, espera você logar na mão e assume dali em diante.

### 4. Ensaio (obrigatório — faça antes das 10h)

```bash
python bot.py --ensaio
```

Isso loga, navega o menu e mapeia a interface, mas **não confirma nada**. Serve
para validar credenciais e seletores enquanto ainda dá tempo de corrigir. Tudo
que ele vê fica salvo em `logs/` (HTML + screenshots).

---

## No dia

### 09h25 — ligue o bot

```bash
python bot.py
```

Ele loga, mantém a sessão viva com pings a cada 2,5 min, sincroniza com o relógio
do servidor e fica em contagem regressiva. **Deixe rodando e não mexa.**

### 09h30–09h55 — enquanto isso

- **Não abra o SIGAA em outra aba nem em outro navegador.** Logar de novo pode
  invalidar a sessão do bot. Uma sessão só.
- Cabo de rede se tiver. Celular com 4G ao lado como plano B.
- Feche o que consome banda (streaming, backup em nuvem, Steam, torrent).
- Deixe a lista de códigos impressa ou num papel, para o caso de assumir na mão.

### 10h00 — o bot dispara sozinho

Ele começa ~0,4 s antes da hora cheia e faz polling curto na virada, porque o
servidor costuma liberar alguns instantes depois do horário nominal. Se cair em
erro conhecido (`fora do período`, erro 500, sessão expirada, "sistema em
manutenção"), ele **repete sozinho** — rápido nos primeiros 45 s, mais devagar
depois.

O navegador está **visível de propósito**. Se algo destoar, você assume o
controle na mesma janela, com a sessão já logada e quente.

---

## Se der errado às 10h

**A extraordinária vai até 14/08.** O dia 7 é a melhor chance, não a única —
gente tranca e desiste de disciplina o tempo todo, e a vaga volta pro balcão na
hora. Deixe o monitor rodando:

```bash
python turmas.py --depto 508 --filtro CIC --monitor 120
```

Ele checa a cada 2 min e **bipa** quando uma turma que estava lotada abre vaga.
Aí é só rodar `python bot.py --agora`.

---

## Diagnóstico rápido

| Sintoma | O que fazer |
|---------|-------------|
| `questionario_pendente` | **Você precisa agir.** Responda a avaliação institucional na janela do navegador. |
| `menu_indisponivel` | A tela da extraordinária ainda não abriu. Normal antes das 10h — o bot repete sozinho. |
| `sessao_expirada` | O bot detecta e reloga sozinho. Se insistir, feche e rode de novo. |
| `nenhuma_turma_marcada` | Código ou turma errados no `config.json`. Confira com `turmas.py`. |
| `fora_do_periodo` | Disparou cedo. É esperado — ele fica batendo até liberar. |
| `parcial` | Parte das turmas entrou. O bot continua tentando só as que faltam. |
| `incerto` | Ele não reconheceu o texto da tela. **Confira no navegador** — pode ter dado certo. |
| Bot travado ou perdido | Assuma na janela do navegador. A sessão está logada. |
| Login rejeitado | Confira o `.env`. Senha do SIGAA é a institucional. |

## Como o bot chega na tela (três caminhos)

Redundância de propósito, porque menu de JSF quebra fácil:

1. **URL direta** — `/sigaa/graduacao/matricula/extraordinaria/matricula_extraordinaria.jsf`.
   Não depende de menu nenhum.
2. **`jscook_action`** — o menu do SIGAA não usa links; ele preenche um campo
   oculto e submete o form. A string da UnB é
   `menu_form_menu_discente_discente_menu:A]#{ matriculaExtraordinaria.iniciar}`
   (o espaçamento é significativo).
3. **Clicar nos textos do menu** — último recurso.

Detalhe importante que só ficou claro pesquisando: na **extraordinária** a
matrícula é **direta, uma turma por vez** — cada linha tem um link
*"Selecionar turma"* que já efetiva. Não existe carrinho nem botão *"Adicionar
Turmas"*; aquilo é o fluxo da matrícula **regular**. O bot faz o ciclo completo
(buscar → selecionar → confirmar com senha) para cada turma da sua lista, e não
repete as que já entraram.

Toda tentativa gera HTML + screenshot em `logs/`, então dá para reconstruir
exatamente o que aconteceu.

---

## Limites e postura

Feito de propósito assim:

- **Uma sessão, uma requisição por vez.** Sem paralelismo, sem enxame de
  conexões. O ritmo é o de uma pessoa atenta apertando F5 — a vantagem vem de
  precisão e preparo, não de volume. Derrubar o SIGAA prejudicaria seus colegas
  e você junto.
- **Sem burlar CAPTCHA** (o CAS da UnB não tem, e se passar a ter, o bot para e
  te devolve o controle).
- **Suas credenciais só na sua máquina**, no `.env`, fora do controle de versão.
- **Nada é confirmado sem você ter rodado o ensaio antes.**

Vale saber: automatizar acesso pode conflitar com as normas de uso dos sistemas
da UnB. Não achei nenhuma regra explícita proibindo, mas a decisão de usar é sua
e o risco também. O bot não faz nada que você não pudesse fazer manualmente —
só faz na hora certa e sem errar o clique.

---

## Arquivos

| Arquivo | Papel |
|---------|-------|
| `bot.py` | Bot principal: login, keep-alive, disparo cronometrado, retry |
| `turmas.py` | Consulta pública de turmas e monitor de vagas |
| `common.py` | Relógio do servidor, log, detecção de erro |
| `recon.py` | Diagnóstico de rede/latência/relógio |
| `config.json` | Suas turmas alvo (você cria a partir do `.example`) |
| `.env` | Suas credenciais (você cria a partir do `.example`) |
| `logs/` | Evidências de cada execução |

---

## Ombros de gigantes

Não inventei o fluxo do zero. Os seletores da tela da extraordinária e a string
do `jscook_action` vêm destes projetos, que já haviam mapeado o SIGAA da UnB:

- [Fabiovieira05/BOT-extraordinaria](https://github.com/Fabiovieira05/BOT-extraordinaria) — tem um dump do portal real da UnB, de onde saíram as ações do menu
- [xGabrielCv/Auto-Matricula-SIGAA-UnB](https://github.com/xGabrielCv/Auto-Matricula-SIGAA-UnB) — IDs de DOM da tela da extraordinária
- [xGabrielCv/Monitorador-Vagas-SIGAA-Unb](https://github.com/xGabrielCv/Monitorador-Vagas-SIGAA-Unb) — a ideia de monitorar a página pública
- [alc0hen/boletim_sigaa](https://github.com/alc0hen/boletim_sigaa) — fluxo de matrícula em HTTP puro e detecção de `expirada.jsp`

Vale saber que `sigaa-api` e `sigaa-cli`, os projetos mais citados quando se
busca "SIGAA API", **não têm módulo de matrícula** — não perca tempo com eles.

## Validado contra o sistema real (ensaio de 07/08, 02h48)

Tudo abaixo foi conferido ao vivo, não é suposição:

- ✅ **Login automático via CAS funciona** com as credenciais do `.env`.
- ✅ **Nenhum questionário pendente** bloqueando a matrícula.
- ✅ **A tela abre pela URL direta**, já agora, antes das 10h — sem depender
  de menu nenhum.
- ✅ **Os seletores estão certos:** `form:checkCodigo`, `form:txtCodigo` e
  `form:buscar` existem na página. (Há também busca por nome, horário, docente
  e unidade, caso a por código falhe.)
- ✅ **A mensagem de fora-do-período** é *"Não está no período de matrícula
  extraordinária"*, e o detector de erro do bot reconhece esse texto.

## As regras da extraordinária, na letra do SIGAA

Lidas da própria tela. Três delas mudam decisões:

1. **"Você pode apenas adicionar novas matrículas. Não é possível excluir ou
   cancelar turmas onde já estiver matriculado."**
   → **Trocar de turma é impossível nesta etapa.** Não adianta planejar sair de
   uma para entrar em outra melhor.
2. **"Só é possível tentar a realização de matrícula em 01 (uma) turma de cada
   vez."** → É por isso que o bot faz o ciclo completo (buscar → selecionar →
   confirmar) uma disciplina por vez, em loop.
3. **"O processamento ocorrerá imediatamente após sua confirmação. Uma vez
   matriculado(a) você não poderá desistir a não ser que efetue um
   trancamento."**
   → **A matrícula é irreversível.** Confira o `config.json` antes de rodar:
   o que o bot pegar, fica.
4. *"Quem confirmar primeiro ocupará a vaga (…) o estudante deve conferir no seu
   histórico se a matrícula foi efetivada, pois existe a possibilidade de que
   outra pessoa tenha confirmado instantes antes."*
   → Mesmo com "sucesso" na tela, **confira o comprovante**. O bot salva
   screenshot de tudo, mas a palavra final é o histórico.
5. *"Tanto as prioridades quanto as reservas por curso não são levadas em conta."*

## Uma armadilha de sessão que custa caro

O `JSESSIONID` do SIGAA é **cookie de sessão**: morre quando o navegador fecha,
mesmo com o perfil persistente do bot. Consequências práticas:

- **Não feche o bot entre o login e as 10h.** Ele precisa ficar rodando desde
  09h25 — é isso que mantém a sessão viva. Reabrir depois significa relogar no
  pior momento.
- **Duas sessões se derrubam.** Isso não é teoria: durante o ensaio, o bot
  logou e a sessão que estava aberta no Chrome caiu na hora. Amanhã, **feche o
  Chrome antes das 9h25** e não abra o SIGAA em lugar nenhum enquanto o bot
  estiver de pé.

</details>
