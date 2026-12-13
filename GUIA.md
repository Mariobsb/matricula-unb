# Guia de uso — Robô de Matrícula SIGAA/UnB

Manual completo da plataforma. Se você só quer instalar, veja o
[README](README.md); aqui está o **passo a passo de cada função**.

> **O que é, em uma frase:** um aplicativo que roda **na sua máquina** e te ajuda
> a monitorar vagas, matricular, trocar de turma, remover/trancar disciplina,
> montar sua agenda semanal e visualizar o fluxograma de qualquer curso da UnB —
> tudo por uma interface gráfica, usando **suas** credenciais, guardadas só no seu
> computador.

---

## Índice

1. [Como a plataforma funciona (visão geral)](#1-como-a-plataforma-funciona)
2. [Instalação e primeira execução](#2-instalação-e-primeira-execução)
3. [Mapa da tela](#3-mapa-da-tela)
4. [Cadastrar sua conta (cofre de credenciais)](#4-cadastrar-sua-conta)
5. [Sincronizar a matrícula e a agenda semanal](#5-sincronizar-a-matrícula-e-a-agenda)
6. [Buscar uma matéria e consultar turmas](#6-buscar-uma-matéria-e-consultar-turmas)
7. [Automações: os modos](#7-automações-os-modos)
8. [O painel de automações](#8-o-painel-de-automações)
9. [Seleção em lote pelo fluxograma](#9-seleção-em-lote-pelo-fluxograma)
10. [Otimizador de grade](#10-otimizador-de-grade)
11. [Remover matrícula e Trancar](#11-remover-matrícula-e-trancar)
12. [Trocar de turma](#12-trocar-de-turma)
13. [Fluxograma adaptável (qualquer curso)](#13-fluxograma-adaptável)
14. [Notificações (toast e Telegram)](#14-notificações)
15. [Atuadores, paralelismo e saúde](#15-atuadores-paralelismo-e-saúde)
16. [Histórico](#16-histórico)
17. [Restrição de horário](#17-restrição-de-horário)
18. [Regras e armadilhas do SIGAA (leia!)](#18-regras-e-armadilhas-do-sigaa)
19. [Glossário](#19-glossário)
20. [Solução de problemas](#20-solução-de-problemas)
21. [Segurança e responsabilidade](#21-segurança-e-responsabilidade)
22. [Rodar para outro aluno](#22-rodar-para-outro-aluno)

---

## 1. Como a plataforma funciona

- **É local.** Sobe um pequeno servidor em `http://127.0.0.1:8765` que só a sua
  máquina enxerga. A interface é uma janela (ou uma aba do navegador) que conversa
  com esse servidor.
- **Suas credenciais ficam no seu PC.** Ficam no **cofre do Windows** (keyring),
  criptografadas, ou num `.env` local — nunca são enviadas para lugar nenhum além
  do próprio SIGAA no login.
- **O robô faz o que você faria à mão.** Ele loga no SIGAA com um navegador
  automatizado (Playwright), navega as telas e clica. A diferença é que faz na
  hora certa, insiste sozinho quando o servidor cai, e vigia vagas 24/7.
- **É "educado" com o SIGAA.** Tem *backoff* (espera crescente após erro) e
  *circuit breaker* (pausa se o servidor começa a falhar em cascata). Não é um
  ataque de força bruta.

Ações **irreversíveis** (matricular, remover, trancar, trocar) **sempre pedem
confirmação** e nunca rodam sozinhas por acidente — inclusive uma tarefa
interrompida por reinício **não** se re-executa: ela vira "interrompida" e só age
de novo se você mandar.

---

## 2. Instalação e primeira execução

**Rota recomendada (Windows):**

```bat
git clone https://github.com/Mariobsb/matricula-unb.git
cd matricula-unb
setup.bat
```

`setup.bat` cria o ambiente, instala as dependências e baixa o Chromium do
Playwright (~150 MB). Depois, para abrir a plataforma:

```bat
iniciar.bat
```

A janela abre com o **fluxograma** no centro. Se a janela nativa não abrir, o app
mostra o endereço `http://127.0.0.1:8765/` — é só abrir no navegador.

**Alternativa sem instalar Python:** baixar o `.exe` da última versão em
**Releases** (experimental — veja o README).

---

## 3. Mapa da tela

A tela tem estas regiões:

| Região | Onde | O que faz |
|---|---|---|
| **Fluxograma** | centro | O grafo do curso: disciplinas por semestre, ligadas por pré-requisito. Você clica nelas. |
| **🎓 Curso** | topo-esquerdo | Trocar de curso/grafo, criar um novo ou atualizar (ver §13). |
| **📅 Minha matrícula** | rodapé | Sua agenda semanal + ações por matéria + o botão **Atualizar** (ver §5 e §11). |
| **Painel do ROBÔ** | direita | O cérebro: automações, otimizador, histórico, config. Abre/fecha pela aba lateral **ROBÔ**. |
| **Legenda e filtros** | à esquerda do painel do robô | Cores dos status, tipos de linha (contínua = obrigatórias, pontilhada = optativa), % do curso e filtro por departamento. Feche no **×** e reabra pelo botão **ⓘ Legenda** da barra do fluxograma. Em janela estreita ela começa recolhida, para não cobrir o grafo. |

Nenhuma região fica por cima da outra. A legenda se posiciona ao lado do painel
do robô, esteja ele aberto ou recolhido, e o fluxograma é enquadrado só no espaço
livre. Ao abrir ou fechar o robô ou a legenda, o grafo se reajusta sozinho. Se você
mexeu no zoom, ele respeita a sua escolha; o **Ajustar visão** volta ao
enquadramento automático. Nomes longos de disciplina quebram em até 3 linhas sem
passar por baixo dos botões do card. O nome completo aparece ao passar o mouse
e no ⚙.

O **painel do ROBÔ** (à direita) tem, de cima para baixo:
- A **conta ativa** com um cadeado 🔒 (clique para gerenciar contas).
- Quatro **indicadores (KPIs)**: **vigiando**, **alerta**, **agindo**, **feitas**.
- Cartões de **saúde dos atuadores** (quantos "braços" o robô tem e o que cada um faz).
- Quatro abas: **Automações**, **Otimizador**, **Histórico**, **Config**.
- Um **log** ao vivo na parte de baixo.

---

## 4. Cadastrar sua conta

O robô precisa logar como você. Duas formas:

**A) Pelo cofre (recomendado):** clique no chip da conta / cadeado 🔒 no painel do
ROBÔ. No formulário **Adicionar aluno**, preencha:

| Campo | Observação |
|---|---|
| matrícula | sua matrícula (9 dígitos, ex.: 2XXXXXXXX) |
| nome | como quiser que apareça |
| login SIGAA | normalmente igual à matrícula |
| senha | a senha institucional |
| CPF | só números |
| nascimento | dd/mm/aaaa |

Clique **Salvar no cofre e ativar**. A senha vai para o keyring do Windows,
**nunca em texto puro**. Preencha **CPF e nascimento**: a tela de confirmação do
SIGAA pede senha e, dependendo do caso, um ou outro — o robô detecta qual
apareceu, mas só se você tiver dado os dois.

**B) Por `.env` (atalho para uma conta):** copie `.env.exemplo` para `.env` e
preencha você mesmo. Na primeira execução o robô migra esse `.env` para o cofre.

> Se você deixar a senha em branco, o robô abre o navegador e espera **você**
> logar na mão, assumindo dali em diante.

**Várias contas:** cadastre quantas quiser; a **ativa** é a que o robô usa. Trocar
de conta no meio de uma ação é seguro — cada tarefa "lembra" com qual conta
começou e nunca loga com a credencial de outro aluno.

---

## 5. Sincronizar a matrícula e a agenda

A área **📅 Minha matrícula** (rodapé) mostra o que você está cursando.

- **Fechada:** um resumo estilo SIGAA — cada disciplina com código, turma, horário
  e sala, além da carga horária total.
- **Aberta (clique na barra):** a **grade semanal** (Seg–Sáb × horas), colorida por
  departamento, e a lista de **Ações por matéria**.

O botão **⟳ Atualizar** (na barra da agenda) faz **duas** coisas:
1. **Lê sua matrícula real no SIGAA** (o Atestado de Matrícula) e reescreve a
   agenda — entra o que você matriculou, sai o que você largou. Faz *login* (~15 s
   na primeira vez) e mostra "sincronizando com o SIGAA…".
2. Força as automações a **checarem vagas naquele minuto**, sem esperar o ciclo.

> Sempre que você mexer na matrícula direto no SIGAA (matricular/retirar pela
> mão), clique em **Atualizar** para a agenda refletir a realidade.

Segurança: o Atualizar só reescreve a seção de matérias cursadas (preserva seu
histórico de aprovadas/equivalências), **faz backup antes** e se recusa a
sobrescrever se a leitura vier vazia.

**Código de horário** (ex.: `24M12`): dígitos = dias (2=Seg, 3=Ter, 4=Qua, 5=Qui,
6=Sex, 7=Sáb); letra = turno (M manhã, T tarde, N noite); últimos dígitos =
"aulas" de 50 min. `24M12` = Seg e Qua, manhã, 08:00–09:50.

---

## 6. Buscar uma matéria e consultar turmas

Há duas portas de entrada:

**Pelo fluxograma:** clique no **código** de uma disciplina no grafo.

**Pela busca:** na aba **Automações**, digite **código ou nome** no campo de busca
e 🔍. Clique no resultado.

Qualquer uma abre o **painel da matéria**, que **consulta as turmas automaticamente**
na base pública do SIGAA e mostra, para cada turma:
- **turma**, **vagas** (livres/ofertadas), **docente**, **horário**;
- um aviso de **choque** se a turma bater com algo que você já cursa.

Dali você escolhe uma turma e cria uma automação (§7). Clicar no **número de
vagas** de uma turma abre direto a tela do SIGAA.

### Qual semestre

O título do painel diz de qual semestre são as turmas (ex.: "2 turma(s) em
2027.1"). Os botões ao lado alternam entre o **vigente** e o **próximo**.

- **Automático (padrão):** o robô lê do SIGAA qual é o semestre vigente. Assim
  que a oferta do semestre seguinte é publicada, ele passa a mostrar a do
  seguinte, que é a que interessa para a próxima matrícula. Em **Config ›
  Período das turmas** você pode fixar um semestre.
- **Cada automação guarda o seu semestre**, mostrado num selo ao lado do código.
  O vigia nunca troca de semestre por conta própria: a "T01" de 2027.1 é outra
  turma, com outro professor e outras vagas, e não a T01 de 2026.2. As
  automações criadas antes desta versão ficam em 2026.2.
- **Só o semestre vigente permite agir.** A tela de matrícula do SIGAA é sempre
  do semestre vigente e escolhe a turma pelo número. Por isso, para uma turma do
  próximo semestre:
  - *Matricular agora*, *Ensaio* e *Monitorar e trocar* ficam desativados.
  - *Monitorar e matricular* só avisa por enquanto. A automação passa a
    matricular sozinha quando esse semestre virar o vigente.

  O robô confere isso três vezes: ao criar a automação, quando a vaga abre e
  logo antes de abrir o navegador. Se não conseguir confirmar no SIGAA qual é o
  semestre vigente, ele não age. Na abertura da matrícula, com o SIGAA
  sobrecarregado, vale a última confirmação. *Remover* e *Trancar* são sempre
  do semestre vigente.
- **Choque de horário:** para uma turma do semestre seguinte, a grade que você
  cursa agora não conta, porque vai acabar. Só valem os seus horários proibidos
  (§17). O otimizador segue a mesma regra.
- **Turmas de semestres já encerrados não aparecem.** A consulta pública do
  SIGAA só lista o semestre vigente e os futuros. Para saber o que um professor
  já deu, use a página pública dele no SIGAA (Docentes › Disciplinas
  Ministradas).

---

## 7. Automações: os modos

Uma "automação" é uma tarefa que o robô executa/vigia. Ao criar, você escolhe o
**modo**:

| Modo | Ícone | O que faz |
|---|---|---|
| **Monitorar e avisar** | 👁 | Fica de olho na turma; **avisa** quando abrir vaga. Não matricula. |
| **Monitorar e matricular** | ✅ | Vigia e, assim que abrir vaga **sem choque/pré-requisito pendente**, matricula sozinho. |
| **Ensaio (não matricula)** | 🧪 | Faz o caminho completo (login, busca, seleção) mas **para antes de confirmar**. Serve para testar. |
| **Matricular agora** | ⚡ | Tenta matricular **imediatamente**, uma vez. |
| **Monitorar e trocar** | 🔄 | Quando abrir vaga na turma alvo, **larga** a turma que você indicar e entra na nova, com rede de segurança (se a nova falhar, reinscreve a antiga). Ver §12. |

Além desses, a agenda tem duas ações que criam tarefas próprias: **🗑 Remover
matrícula** e **🔒 Trancar** (§11).

**Regra de ouro:** só o modo decide se o robô age sozinho. Um "Monitorar e avisar"
**nunca** vira matrícula automática — mesmo que a vaga esteja limpa.

**Como criar:** abra a matéria (§6) → clique na **turma** desejada → escolha o
**modo** → (se for trocar, informe qual turma larga) → confirmar. A tarefa aparece
na aba **Automações**.

---

## 8. O painel de automações

Cada automação vira um **cartão** na aba **Automações**, com:
- o **modo** e a disciplina/turma;
- o **estado** atual (ver glossário): vigiando, alerta, agindo, concluída, etc.;
- **detalhes ao vivo**: vagas (livres/ocupadas/ofertadas), **última consulta**
  (horário), docente, avisos (ex.: choque, pré-requisito, co-requisito);
- botões: **cancelar** e, quando há vaga aberta e tudo limpo, **executar** (dispara
  a ação na hora).

Os quatro **KPIs** no topo resumem tudo: quantas tarefas estão **vigiando**, em
**alerta** (vaga aberta), **agindo** (executando) e **feitas** (concluídas).

Quando uma vaga abre numa tarefa de "avisar", o cartão vai para **alerta** e você
recebe notificação; aí decide se clica **executar**. Nas de "matricular", se a
vaga estiver limpa, ele age sozinho.

---

## 9. Seleção em lote pelo fluxograma

O fluxograma não é só visual: dá para **selecionar várias disciplinas** e criar
automações de uma vez. Selecione as matérias no grafo; aparece uma **barra de
seleção** onde você informa a turma de cada uma e dispara o mesmo modo para todas.
Útil para montar a vigília do semestre inteiro em segundos.

O otimizador (§10) também tem um atalho "vigiar a grade sugerida", que cria
automações de **avisar** para todas as turmas da grade que ele montou.

---

## 10. Otimizador de grade

Na aba **Otimizador** você lista **desejos** (disciplinas que quer), com
**prioridade**, e o robô monta a **melhor grade possível sem choque**, respeitando
suas **restrições de horário** (§17) e o que você já cursa.

- Adicione um desejo pelo campo **add código (ex.: EPR0064)** → **+ desejo**.
- Ajuste prioridade/obrigatoriedade.
- Ele busca as turmas ao vivo, resolve por *backtracking* (com poda) e devolve a
  combinação que maximiza prioridade e folga de vagas, sem conflito de horário.
- Um clique transforma a grade sugerida em automações de vigília.

---

## 11. Remover matrícula e Trancar

Na agenda aberta (§5), cada matéria tem dois botões:

- **🗑 Remover matrícula** — faz a **retirada** da disciplina no SIGAA (o mesmo
  fluxo validado ao vivo). **Irreversível.** Pede confirmação e **avisa antes** se
  a remoção pode derrubar um **co-requisito** matriculado (ex.: remover Circuitos
  Lógicos pode derrubar o Laboratório junto).
- **🔒 Trancar** — solicita o **trancamento** da disciplina. É **fail-closed**: o
  trancamento de disciplina costuma abrir **só no meio do semestre**, então fora do
  período o robô **avisa e não faz nada**; e como esse fluxo ainda não foi validado
  numa tela real, ele **aborta** se a tela não bater exatamente — nunca clica no
  escuro.

> **Regra do SIGAA que pega muita gente:** é permitida **apenas UMA retirada da
> mesma matrícula e turma** pelo Portal do Discente. Se você já retirou uma
> disciplina uma vez neste período e rematriculou, o portal **não deixa retirar de
> novo** — o robô detecta isso e avisa claramente ("já foi retirada antes"). Nesse
> caso, o caminho é **trancar** (meio do semestre) ou a **coordenação**.

Ambas as ações pedem confirmação na tela antes de qualquer coisa irreversível.

---

## 12. Trocar de turma

O modo **🔄 Monitorar e trocar** serve para "quero sair da turma X e entrar na Y
quando a Y tiver vaga". Você indica a turma **alvo** (a que quer) e a turma que vai
**largar**. O robô:
1. Vigia a turma alvo.
2. Quando abre vaga, **larga** a atual e **entra** na nova.
3. Se a nova falhar, **reinscreve** a que largou (rede de segurança).
4. Se largar a atual fosse derrubar um co-requisito, ele **recusa** e te avisa
   para fazer na mão.

Lembre da regra da retirada única (§11): a troca também depende de conseguir
largar a turma atual.

---

## 13. Fluxograma adaptável

O fluxograma começa na **Engenharia Mecatrônica**, mas serve para **qualquer curso
da UnB**. Na barra **🎓 Curso** (topo-esquerdo):

- **Selecionar** (menu) — troca entre os grafos já criados.
- **＋ Novo** — abre a lista dos **159 cursos** de graduação (com filtro por nome).
  Ao escolher, o robô **extrai a estrutura curricular pública do SIGAA ao vivo**
  e monta o grafo: obrigatórias por semestre e optativas num bloco abaixo, ligadas
  por pré-requisito. Roda em segundo plano, com o progresso na tela. Um curso com
  centenas de optativas leva alguns minutos, porque o robô consulta a ficha de cada
  uma. Dá para continuar usando o robô enquanto isso.
- **⟳** — **atualiza** o grafo do curso atual relendo a estrutura no SIGAA.

Cada grafo fica salvo em `dados/grafos/<curso>.json`, junto com os **requisitos de
carga horária** do curso (total mínimo, obrigatórias, mínimo de optativas, teto de
eletivas). Pela linha de comando, `python curriculo_scraper.py enriquecer todos`
completa os grafos antigos sem refazê-los.

**Optativas.** Ficam num bloco abaixo dos semestres, marcadas com `OPT`. O
pré-requisito segue a regra oficial do SIGAA com E/OU: o modal mostra a regra e se
ela já foi cumprida. Se a consulta ao SIGAA falhar, a disciplina aparece como
**"pré-requisito não verificado"**, nunca como "sem pré-requisito". Rode o ⟳ de
novo depois.

As linhas que chegam ou saem de uma optativa são **pontilhadas em verde-petróleo**,
e as da cadeia de pré-requisitos das obrigatórias são **contínuas**. Assim dá para
distinguir as duas mesmo com o grafo cheio. O botão **Ocultar optativas**, na
barra do fluxograma, tira do grafo as optativas que você ainda não cursou e as
linhas delas. As já cursadas e as em andamento continuam no bloco, e o bloco
encolhe para caber só nelas. O botão passa a mostrar **Mostrar optativas (+N)**, onde N é quantas estão
ocultas, e a escolha fica salva. Marcar uma optativa como cursada (✓) com o
bloco oculto faz ela aparecer na hora.

### Integralização (% do curso)

O card **Integralização do curso** fica no painel do robô, e a legenda do
fluxograma mostra o mesmo número. A regra é a do histórico do SIGAA:

> obrigatórias (até o total obrigatório) + optativas e eletivas (eletivas até o
> teto do curso), somadas até o mínimo de optativas, divididas pelo total mínimo.

- **Optativa** = disciplina da estrutura do seu curso. **Eletiva** = disciplina de
  fora da estrutura (módulo livre). Ela só conta até o teto (360 h na Mecatrônica).
- Disciplinas equivalentes contam **uma vez só**.
- O card mostra três números: o **oficial de hoje**, o **com aproveitamento
  previsto** e a **projeção se você passar nas matérias em curso**.
- Se aparecer **≈** ou "estimativa", os requisitos do curso no SIGAA não fecham com
  o total mínimo e o número é aproximado.

**Aproveitamento de estudos** (disciplina de outro curso que você vai aproveitar).
Cadastre em `dados/dados_aluno.json`:

```json
"aproveitamentos": [
  {"codigo": "FDD0006", "nome": "Introdução ao Direito 1", "ch": 60,
   "equivale_a": "FDD0155", "status": "previsto"}
]
```

- `equivale_a` — a disciplina da sua estrutura que ela substitui. A equivalência
  aparece na ficha pública do componente no SIGAA.
- `status`:
  - `previsto` entra no % "com previsto", e o nó fica com **borda tracejada
    laranja** no fluxograma.
  - `deferido` passa a contar no % oficial.
  - `indeferido` nunca conta.
- O robô recarrega o arquivo sozinho quando você o salva: basta reabrir ou
  atualizar a tela.

### Ementas

A ementa oficial vem da ficha pública do componente no SIGAA, sem login. É a mesma
ficha de onde o robô já lê os pré-requisitos.

- **No card:** clique numa disciplina. O modal mostra a ementa oficial. Na
  primeira vez ele busca no SIGAA, o que leva uns 3 segundos, e guarda a
  resposta. Depois disso abre na hora, mesmo sem internet. "atualizar" baixa de
  novo. Alguns componentes não têm ementa cadastrada no SIGAA, e o modal diz isso.
- **O curso inteiro:** o botão **📄 Ementas**, na barra de curso, abre em outra
  aba uma página com todas as ementas do curso, agrupadas por semestre e com as
  optativas no fim. A página tem filtro por palavra e o botão **Imprimir / salvar
  PDF**. Se faltar alguma, o botão **Baixar agora do SIGAA** baixa as que faltam,
  uma ficha por vez, e recarrega a página. Cada ficha leva de 3 a 8 s, conforme
  o SIGAA. Um curso de 80 disciplinas leva de 5 a 10 minutos.
- **Pela linha de comando:** `python ementas.py --curso mecatronica` baixa as que
  faltam, e `python ementas.py ENE0082 MAT0025` mostra e guarda disciplinas
  avulsas. Acrescente `--forcar` para baixar de novo.

O cache fica em `dados/ementas.json`, fora do git, e vale para todos os cursos: uma
disciplina comum a vários grafos é baixada uma vez só.

---

## 14. Notificações

Na aba **Config** você liga:
- **Toast do Windows** — um aviso na área de trabalho quando abre vaga / uma ação
  acontece.
- **Telegram** (opcional) — informe o **token do bot** e o **chat id** para receber
  os avisos no celular. Há um botão de **testar**.

Você é avisado quando: abre vaga numa turma vigiada, uma matrícula é feita, uma
troca dá certo/errado, ou uma retirada fica em estado incerto.

---

## 15. Atuadores, paralelismo e saúde

O robô tem um **pool de atuadores** (por padrão 3) — "braços" que agem em paralelo.
Isso deixa ele vigiar/agir em várias disciplinas ao mesmo tempo sem atropelar.
Na aba **Config** dá para mudar quantos atuadores rodam.

Cada atuador aparece como um **cartão de saúde** no painel, mostrando se está
ocioso, agindo (e em quê) ou pausado. Há um **circuit breaker**: se o SIGAA começa
a recusar logins em cascata, os atuadores pausam por um tempo e voltam sozinhos —
para não insistir num servidor caído.

Idempotência: dois atuadores **nunca** agem na mesma disciplina ao mesmo tempo.

---

## 16. Histórico

A aba **Histórico** guarda os eventos (o que o robô fez e quando): buscas, alertas
de vaga, matrículas, erros. O log ao vivo no rodapé do painel mostra o que está
acontecendo agora; o histórico é a memória de longo prazo.

---

## 17. Restrição de horário

Você pode marcar faixas **proibidas** (ex.: "terça e quinta à tarde, impossível").
O otimizador e as checagens de choque **respeitam** essas faixas: uma turma que
caia num horário proibido é tratada como conflito, mesmo que tecnicamente "caiba"
na grade. Isso faz o robô pesar o horário pela **viabilidade de comparecer**, não
só pela ausência de sobreposição.

As restrições ficam em `dados/dados_aluno.json` (`horarios_proibidos`).

---

## 18. Regras e armadilhas do SIGAA

Coisas que o SIGAA impõe e que mudam decisões:

- **Matrícula é irreversível.** Uma vez matriculado, você não "desmatricula" — só
  **retira** (no período) ou **tranca**. Confira antes de mandar matricular.
- **Uma retirada por turma pelo portal.** Já explicado no §11 — a segunda é
  bloqueada.
- **Trancamento de disciplina abre no meio do semestre**, não agora.
- **Sessão única importa.** O `JSESSIONID` do SIGAA morre ao fechar o navegador.
  Não fique abrindo o SIGAA em outra aba enquanto o robô trabalha — uma sessão só.
- **Questionário de avaliação pendente** intercepta a navegação e te joga em
  `questionarios.jsf` sem avisar. Se o robô parar com esse aviso, **responda a
  avaliação** no navegador.
- **Sob carga (abertura de matrícula)** o servidor recusa conexões; é o caso
  normal — o robô insiste sozinho. Vagas por desistência duram segundos.

---

## 19. Glossário

**Modos:** avisar, matricular, ensaio, agora, trocar, largar (remover), trancar.

**Estados de uma automação:**

| Estado | Significa |
|---|---|
| criada / recusada | acabou de nascer / foi barrada (motivo no cartão) |
| vigiando | de olho na vaga |
| alerta | vaga aberta — pode agir |
| na_fila / executando | esperando um atuador / agindo agora |
| concluída | terminou com sucesso |
| sem_vaga | não havia vaga |
| falha | deu erro (motivo no cartão) |
| interrompida | parou por reinício do app; **não** re-executa sozinha |
| cancelada | você cancelou |

**Alguns resultados de retirada/trancamento:** `retirada`/`trancada` (sucesso),
`ja_retirada_antes` (bloqueada pela regra do SIGAA), `indisponivel` (fora do
período), `incerta` (o clique pode ter saído — confira no SIGAA).

**Horário** `24M12`: dias 2 e 4 (Seg/Qua), turno M (manhã), aulas 1 e 2
(08:00–09:50).

---

## 20. Solução de problemas

| Sintoma / mensagem | O que fazer |
|---|---|
| A agenda não mostra uma matéria que matriculei | Clique **⟳ Atualizar** — ele relê o SIGAA. |
| "Remover matrícula" falhou com **ja_retirada_antes** | Regra do SIGAA (§11): já retirou essa turma uma vez. Use **Trancar** ou a coordenação. |
| **retirada incerta** | O clique pode ter saído mas o robô não confirmou. **Confira a disciplina no SIGAA** antes de tentar de novo. |
| **falha_login** | Confira login/senha no cofre. Se persistir, o circuit breaker pausa e volta sozinho. |
| **tela indisponível** | A tela do SIGAA não abriu (servidor sob carga ou fora do período). O robô repete sozinho. |
| **questionário pendente** | Responda a avaliação institucional no navegador. |
| Trancar não faz nada | Normal fora do período — o trancamento de disciplina abre no meio do semestre. |
| A janela não abre | Use o endereço `http://127.0.0.1:8765/` no navegador. |
| Choque marcado numa turma que eu quero | O robô respeita seus horários proibidos (§17); ajuste-os se for o caso. |

---

## 21. Segurança e responsabilidade

- **Suas credenciais ficam só na sua máquina** (keyring ou `.env` local, fora do
  controle de versão). Não são enviadas a nenhum servidor além do SIGAA no login.
- **Nada irreversível sem confirmação.** Matricular, remover, trancar e trocar
  pedem sua confirmação; e o app nunca re-executa uma ação interrompida por
  reinício.
- **Uma sessão, ritmo humano.** O robô não abre enxame de conexões nem burla
  CAPTCHA (o CAS da UnB não tem; se passar a ter, ele para e te devolve o
  controle).
- Automatizar acesso **pode conflitar com as normas de uso** dos sistemas da UnB.
  O robô não faz nada que você não pudesse fazer à mão — mas a decisão de usar, e o
  risco, são seus.

---

## 22. Rodar para outro aluno

O **cofre** guarda várias contas. Para ajudar um colega: cadastre a conta dele
(§4), deixe-a **ativa**, e o robô passa a trabalhar com a matrícula dele — sem
misturar com a sua. Cada conta tem seus próprios dados acadêmicos e seu próprio
perfil de navegador. Ao compartilhar o app (via git), **cada um cadastra a própria
conta**; nada pessoal seu vai junto (ver README e `.gitignore`).

---

*Dúvida que este guia não cobre? Abra uma issue no repositório.*
