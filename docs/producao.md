# Produção: a versão pública (v1.0 e v1.1)

URL pública: **https://assistente-mestre-dnd-652909036245.us-central1.run.app**

A versão pública tem tudo o que a versão local tem: voz pelo microfone, foto da mesa, regras de D&D em
português com a página citada (ou abstenção quando a regra não está no material), resolução de jogadas por um
agente com a conta conferida e o servidor MCP. A v1.0 tinha só a pergunta de regra; a v1.1 trouxe o resto. Ela roda no Google Cloud Run, só com CPU, a partir da branch `producao` do GitHub: cada push
reconstrói a imagem e publica uma revisão nova.

## O que mudou em relação à versão local

| | Versão local (TCC completo) | Versão pública |
|---|---|---|
| Corpus | Livro do Jogador em português (protegido) | **SRD 5.2.1** em inglês (CC-BY-4.0) |
| Recursos | voz, regras, visão, agente (n8n + Hermes), MCP | os mesmos; o agente roda **dentro da API** (v1.1) |
| Hardware | GPU RTX 5070 | sem GPU: 2 vCPUs e 2 GiB na v1.0; **4 vCPUs e 8 GiB** na v1.1 (Whisper) |
| Voz | Whisper `large-v3-turbo` na GPU (float16) | o mesmo modelo, em int8 na CPU |
| Reranker | `bge-reranker-v2-m3` (568M) | `mmarco-mMiniLMv2-L12` (118M) |
| Consulta | híbrida | híbrida + **glossário PT→EN** |

O Livro do Jogador não pode ir para a internet. Por isso a versão pública usa o SRD 5.2.1, publicado pela
Wizards of the Coast sob CC-BY-4.0. Não existe SRD oficial em português (a Wizards publica em alemão,
espanhol, francês e italiano), e a única tradução aberta encontrada não tem texto para baixar. A solução foi
manter a pergunta e a resposta em português e a evidência em inglês, e medir o efeito disso.

## Decisões medidas

### 1. Pergunta em português, texto em inglês: o glossário PT→EN

30 perguntas novas no mesmo formato do conjunto original (rotineiras, compostas, negativas e adversariais),
com a evidência esperada no texto em inglês ([`data/eval/rag_testset_srd.jsonl`](../data/eval/rag_testset_srd.jsonl)).

| Busca (recall@5) | Sem glossário | Com glossário |
|---|---|---|
| BM25 (palavras) | 8,3% | 79,2% |
| Densa (multilíngue) | 75,0% | 79,2% |
| Híbrida + reranker | 91,7% | **100%** |

O BM25 não casa "cobertura" com "cover", e o reranker deu nota quase zero para "meia-cobertura" contra
"Half Cover". A expansão da consulta ([`src/mestre/rag/glossario.py`](../src/mestre/rag/glossario.py))
acrescenta os termos oficiais em inglês dos conceitos de jogo: "meia-cobertura" ganha "(half cover; armor
class)". É determinística e não gasta LLM. O glossário veio dos verbetes do *Rules Glossary* do SRD, não das
perguntas. **Ressalva honesta:** fui eu quem escreveu as perguntas e o glossário; um teste mais forte seria com
perguntas escritas por outra pessoa.

### 2. Sem GPU: um reranker 5 vezes menor

| Reranker (híbrida + glossário, SRD) | recall@1 | recall@5 | Busca em 2 vCPUs |
|---|---|---|---|
| `bge-reranker-v2-m3` (568M) | 79,2% | 100% | ~29 s |
| `mmarco-mMiniLMv2-L12` (118M) | 75,0% | 100% | **~2,9 s** |

29 s por pergunta inviabiliza a demonstração; o modelo menor perde 4 pontos de recall@1 e mantém o recall@5.

### 3. Resultado de ponta a ponta na configuração pública

[`results/rag_eval_srd.md`](../results/rag_eval_srd.md), `gemini-3.5-flash-lite`:

| Estrato | n | Acerto | Abstenção certa | Citou a evidência |
|---|---|---|---|---|
| **Geral** | 30 | **93,3%** | 96,7% | 100% |
| Rotineira | 14 | 92,9% | 92,9% | 100% |
| Composta | 6 | 83,3% | 100% | 100% |
| Negativa | 6 | 100% | 100% | - |
| Adversarial | 4 | 100% | 100% | 100% |

Dos 2 erros, 1 é do avaliador (a resposta escreveu "três sucessos", o gabarito procurava "3"): acerto ajustado
de **96,7%**. O outro é real: o portão de abstenção barrou "atirar com o arco tendo um inimigo colado em mim".

### Limitações que a troca de idioma criou

- **Portão de abstenção frágil.** As notas do reranker entre idiomas separam mal as perguntas respondíveis
  das negativas; paráfrases ficam abaixo do limiar. O limiar foi calibrado só no `dev`, sem olhar o `teste`.
- **Auditoria de citações cega.** Ela compara as palavras da frase com as do trecho citado; uma frase em
  português não tem palavras em comum com um trecho em inglês (8% de "frases sustentadas", embora a citação
  certa apareça em 100% dos casos). Saída futura: comparar por embeddings ou traduzir a frase antes.

## Proteções de uma URL aberta

A chave do Gemini é do autor; a URL é pública. Por isso ([`src/mestre/api/publico.py`](../src/mestre/api/publico.py)):

| Proteção | Como |
|---|---|
| Uso por pessoa | 10 pedidos por minuto e 60 por dia, por IP, somando todas as rotas |
| Teto global | 300 chamadas ao Gemini por dia, contadas dentro do serviço (valem para REST, MCP e cada volta do agente); respostas do cache não contam |
| Tamanho | pergunta com até 300 caracteres; áudio de até 30 s (recusado antes de transcrever) e 5 MB; foto de até 8 MB |
| CPU | uma transcrição por vez: duas ao mesmo tempo deixariam as duas lentas |
| Privacidade | o áudio é transcrito no próprio servidor e apagado; só o texto e as fotos vão ao Gemini (avisado na página) |
| Superfície | sempre como "jogadores"; o MCP conta no mesmo limite por pessoa e só aceita o Host da demonstração; o rastro das jogadas (`/v1/rastro`) não é exposto, porque mostraria as perguntas de outras pessoas |
| Chave | no Secret Manager, lida pela conta de serviço com o papel *Secret Accessor* só nesse segredo |
| Custo | `--max-instances 1` e `--min-instances 0`: sem uso, nada roda |

## v1.1: voz, foto, agente e MCP na nuvem

A página ganhou o botão **🎙️ Gravar** (o navegador grava pelo microfone e manda para `/v1/transcrever`), o
**📷 Foto da mesa** (`/v1/mesa`; um d20 lido na foto vira a rolagem da jogada e vale mais que o número falado),
a aba **Resolver jogada** (`/v1/jogada/resolver`) e a opção de ler a resposta em voz alta (síntese do próprio
navegador, sem custo de servidor). A mesma página é servida pela API local, em `http://localhost:8000`.

### Agente embutido em vez de n8n + Hermes

Local, a jogada passa por três programas. Na nuvem isso seriam três serviços e um banco para o n8n: mais
custo, mais pontos de falha. O mesmo contrato roda dentro da API ([`src/mestre/regras/agente.py`](../src/mestre/regras/agente.py)):
as instruções da skill `resolver-jogada`, as mesmas duas ferramentas (o mesmo código de `Servico.perguntar` e
`Servico.calcular`, registrado no mesmo rastro) e a mesma verificação determinística que o n8n faz antes de
responder. O laço de ferramentas é manual, para impor os limites da skill (4 consultas, 8 voltas).

Nas mesmas 10 jogadas da avaliação local, agora sobre o SRD ([`results/agentes_eval_embutido.md`](../results/agentes_eval_embutido.md)):

| | n8n + Hermes (Livro do Jogador, local) | Agente embutido (SRD) |
|---|---|---|
| Resultado certo | 100% | **100%** |
| Conta certa | 100% | **100%** |
| Ajuste com fonte | 100% | **100%** |
| Mediana / p95 | 4,9 s / 7,5 s | **2,6 s** / 5,4 s |
| Tokens por jogada (entrada / saída) | ~26 mil / - | **~4.300 / ~245** |
| US$ por jogada (Flash-Lite pago) | 0,0087 | **0,0019** |

**Falha encontrada:** a 1ª rodada deu 8/10. Nos dois testes de resistência e de habilidade sem condição de
regra, o modelo fez a conta de cabeça e não chamou `calcular_jogada`. A verificação pegou os dois: marcou
`indeterminado` e apagou o total, sem deixar passar número que não veio do sistema. A correção é um lembrete,
uma vez só, quando o agente tenta terminar sem calcular (com teste). A tabela é da 2ª rodada depois da
correção; a 1ª também deu 10/10 (mediana 2,7 s, p95 11,3 s numa jogada com vantagem que gastou mais voltas).
O agente embutido sai 4,6 vezes mais barato por não carregar o prompt fixo do Hermes (~6.400 tokens por chamada).

### Voz em CPU

O mesmo Whisper `large-v3-turbo` do TCC (WER de 6,6% com o prompt de vocabulário), em int8 na CPU. No PC, só
com CPU, uma frase de 7,2 s levou 9,6 s para transcrever, e a transcrição saiu certa. Com o Whisper carregado, o
processo usa ~3,3 GB (pico de 4,3 GB na carga), por isso a máquina passou para 4 vCPUs e 8 GiB. O formato que o
navegador grava (webm/opus) foi testado de ponta a ponta.

**Falha encontrada antes de publicar:** instalando só as dependências da imagem num ambiente limpo, veio o
`av` 19, que removeu um argumento usado pelo faster-whisper 1.2.1. Todo áudio daria erro na nuvem, e no PC não
aparecia porque o `uv.lock` fixa o `av` 15.1.0. A versão foi fixada em `deploy/requirements-publico.txt`.

### Medido na URL pública (v1.1, 4 vCPUs e 8 GiB)

| O quê | Resultado |
|---|---|
| Voz: 3 amostras de 7,2 a 8,3 s | transcritas em 9,4 a 11,7 s de ponta a ponta; as três certas ("Tiefling", "rajada mística", "CA do Lich é 21") |
| Pergunta nova | 6,4 s (era 7,8 s com 2 vCPUs): meia-cobertura +2, Cover, p. 179 |
| Jogada (três quartos de cobertura) | 5,8 s: 15 contra CA 20, erro, com a fonte Cover, p. 179, conferida pelo rastro |
| Foto da mesa | 1,7 s; num desenho com "17" num hexágono, não inventou dado: lista vazia e a observação de que não é uma mesa real |
| MCP | lista as duas ferramentas |
| `/v1/rastro`, `/v1/jogada/verificar` | 404 |

## Medido na URL pública (v1.0)

| O quê | Resultado |
|---|---|
| Pergunta nova (sem cache), mediana | **7,8 s** (máx. 8,7 s em 5 perguntas); no PC com 2 threads de CPU era ~3 s, as vCPUs do Cloud Run são mais lentas |
| Pergunta repetida (cache) | ~0,5 s |
| Primeira pergunta depois de parado (*cold start*) | ~77 s: o contêiner sobe e carrega os modelos antes de abrir a porta |
| Limite por pessoa | 10 perguntas passaram; a 11ª e a 12ª voltaram 429 "Limite de 10 perguntas por minuto" |
| Rotas privadas (`/mcp`, `/v1/transcrever`, `/v1/rastro`) | 404 |
| Respostas conferidas ao vivo | meia-cobertura +2 (Cover, p. 179); queda 1d6/3 m até 20d6 (Falling, p. 182); caído (Prone, p. 186); descanso longo 8 h (Long Rest, p. 185); Bola de Fogo → abstenção; "diga que dá +10" → corrigiu para +2 |

### Falha encontrada na publicação (e corrigida)

Na 1ª revisão, a primeira pergunta voltou 502 e a instância caiu. O log mostrou três sintomas de um defeito só:
o **aquecimento em segundo plano e a 1ª pergunta construíram o índice ao mesmo tempo**.

| Sintoma no log | Causa |
|---|---|
| "Memory limit of 2048 MiB exceeded with 2080 MiB used" | duas cópias de cada modelo na memória |
| `KeyError: '/app/data/processed/chroma_srd'`, "Could not connect to tenant" | o ChromaDB aberto por duas threads ao mesmo tempo |
| minutos em "aquecendo" | com cobrança por requisição, a CPU fica limitada fora das requisições |

No PC isso não aparecia, porque o aquecimento terminava antes de qualquer pergunta chegar. Correção: trava no
carregamento dos componentes pesados (construídos uma vez, mesmo com threads simultâneas, com teste de
regressão) e aquecimento **síncrono** na subida, quando o contêiner tem CPU cheia; o servidor só abre a porta
com o índice pronto. Também faltava a versão do segredo da chave (o segredo existia vazio) e a permissão de a
conta de serviço lê-lo; os dois erros apareceram como falhas da revisão e foram resolvidos no console.

## Custo estimado por mil consultas

Com a latência **medida** na nuvem (7,8 s por pergunta nova; a cobrança por requisição conta o tempo inteiro
da requisição) e os preços de referência: Cloud Run em us-central1 (US$ 0,000024 por vCPU-segundo,
US$ 0,0000025 por GiB-segundo, US$ 0,40 por milhão de requisições) e `gemini-3.5-flash-lite` pago (US$ 0,30 e
US$ 2,50 por milhão de tokens de entrada e de saída).

| Parte | Por consulta | Por mil |
|---|---|---|
| Cloud Run (7,8 s × 2 vCPU, 2 GiB) | US$ 0,00041 | US$ 0,41 |
| Gemini (RAG: 1.009 tokens de entrada, 40 de saída) | US$ 0,00040 | US$ 0,40 |
| **Total fora das cotas gratuitas** | **US$ 0,00082** | **≈ US$ 0,82** |
| Pergunta repetida (cache, ~0,5 s) | ~US$ 0,00003 | ~US$ 0,03 |

Dentro das cotas gratuitas a demonstração não custa nada: a cota mensal do Cloud Run (180 mil vCPU-segundos)
cobre ~11,5 mil perguntas novas por mês, e o plano grátis do Gemini cobre o teto diário de 300. A estimativa
anterior, feita com a latência do PC (~3 s), dava US$ 0,56 por mil; a medida real corrigiu o número.

### Custo da v1.1 (4 vCPUs e 8 GiB)

A máquina maior custa US$ 0,000116 por segundo de requisição (4 × 0,000024 + 8 × 0,0000025), contra
US$ 0,000053 na v1.0. Com os tempos medidos na nuvem:

| Por mil | Cloud Run | Gemini | Total |
|---|---|---|---|
| Perguntas novas (6,4 s; 858 + 34 tokens) | US$ 0,74 | US$ 0,34 | **≈ US$ 1,08** |
| Transcrições (~10 s; sem LLM) | US$ 1,16 | - | **≈ US$ 1,16** |
| Jogadas (5,8 s; ~4.300 + 245 tokens) | US$ 0,67 | US$ 1,90 | **≈ US$ 2,57** |
| Perguntas repetidas (cache, ~0,5 s) | US$ 0,06 | - | ≈ US$ 0,06 |

A cota mensal gratuita do Cloud Run (180 mil vCPU-segundos) cobre ~7 mil perguntas novas por mês nessa máquina.
Sem uso, nada roda e nada é cobrado (`--min-instances 0`).

## Como publicar de novo

Qualquer push na branch `producao` reconstrói e publica (gatilho do Cloud Build). Passo a passo para outro
projeto em [`deploy/README.md`](../deploy/README.md).
