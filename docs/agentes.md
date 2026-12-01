# Agentes heterogêneos: n8n + Hermes + API do assistente

Três processos, um contrato, tudo rodando nativo no Windows e preso a `127.0.0.1`:

| Processo | Como roda | Papel | Por que ele |
|---|---|---|---|
| **n8n** 2.x | Node 24 portátil (`agentes/iniciar.ps1`), porta 5678 | gatilho (webhook), validação de entrada, *timeout*, *fallback* e resposta HTTP | ótimo para integração e roteamento determinístico; ruim para raciocínio em várias etapas |
| **Hermes Agent** | nativo no Windows, API compatível com OpenAI na porta 8642 | executa a skill `resolver-jogada`: lê a narração, decide quais regras consultar e monta a resposta | o número de consultas muda com a narração, e decompor isso é o ponto forte de um agente |
| **API do assistente** | `uvicorn mestre.api.app:app`, porta 8000 (GPU) | duas portas para o mesmo serviço: REST em `/v1` (n8n) e **MCP em `/mcp`** (Hermes) | concentra regras, evidência, abstenção e a conta da jogada |

## Diagrama de chamadas

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente (celular/script)
    participant N as n8n (workflow)
    participant H as Hermes (skill resolver-jogada)
    participant A as API do assistente
    participant G as Gemini

    C->>N: POST /webhook/jogada {texto}<br/>X-Request-ID, Idempotency-Key
    N->>N: Validar contrato (422 se inválido)
    N->>H: POST /v1/chat/completions "/resolver-jogada {...}"<br/>Bearer, X-Request-ID (timeout 120 s)
    loop para cada condição de regra na narração (máx. 4)
        H->>A: MCP consultar_regra(pergunta, request_id)
        alt pergunta já respondida (cache)
            A-->>H: resposta gravada, sem LLM
        else
            A->>G: resposta com citação (ou abstenção no portão, sem LLM)
            A-->>H: {status, resposta, fontes}
        end
    end
    H->>A: MCP calcular_jogada(d20, bônus, ajustes com fonte)
    A-->>H: total, CA/CD efetiva, resultado (determinístico)
    H-->>N: JSON da jogada
    N->>A: POST /v1/jogada/verificar (saída do agente × rastro da jogada)
    A-->>N: jogada corrigida + {confere, divergencias}
    N-->>C: 200 {modo: "agente", jogada, verificacao}
    alt Hermes falhou ou estourou o tempo
        N->>A: POST /v1/perguntar (fallback, Idempotency-Key = "fallback-"+chave)
        A-->>N: regra com citação
        N-->>C: 200 {modo: "degradado", regra}
    else API também caiu
        N-->>C: 503 {tentar_novamente: true} + Retry-After
    end
```

## Decisões de projeto

**1. A ferramenta do agente é MCP, não um script de terminal.** Na primeira versão, a skill mandava o
Hermes rodar `python assistente.py` no terminal. Isso exigia o *toolset* de terminal ligado, e a própria
documentação do Hermes avisa que a API dele dá acesso a todas as ferramentas habilitadas, inclusive
comandos no computador. Uma narração maliciosa virava risco real. Com MCP, o agente enxerga só duas
ferramentas (`consultar_regra` e `calcular_jogada`), com entrada validada por schema, e o terminal pode
ficar desligado. Bônus: a mesma configuração funciona nativo, em Docker ou na nuvem, sem caminhos de script.

**2. A conta é código, não LLM.** O agente decide *o que* se aplica, e `calcular_jogada`
([`src/mestre/regras/jogada.py`](../src/mestre/regras/jogada.py)) faz a aritmética. Ela escolhe o d20 na
vantagem/desvantagem, soma, ajusta a CA/CD e trata 20 e 1 naturais (citando *Rolando 1 ou 20*, p. 196).
LLMs erram soma e esquecem casos de borda, código não. Cada ajuste carrega a fonte que veio do RAG, então
o resultado continua auditável.

**3. O agente só vê o perfil "jogadores".** A ferramenta MCP não aceita o parâmetro `perfil`: as notas
secretas do Mestre nunca chegam ao agente, mesmo que a narração peça.

**4. Cache de regras.** As mesmas regras voltam o tempo todo na mesa. O cache guarda a resposta pela
pergunta normalizada (sem caixa, acento ou pontuação), separada por perfil. Ele invalida sozinho quando
muda o índice, o modelo, o prompt ou o limiar. Só `ok` e `abstencao` entram, erro nunca. É diferente da
idempotência, que trata a *mesma requisição* repetida.

**5. Proteção do `/mcp` contra DNS rebinding.** O endpoint só aceita `Host` local (`127.0.0.1`,
`localhost`, `::1`). Um site malicioso aberto no navegador não alcança a API local: devolve 421, coberto
por teste. Para o Hermes em contêiner, `MESTRE_MCP_HOSTS="host.docker.internal:*"` acrescenta o host sem
desligar a proteção.

**6. A saída do agente é conferida contra o rastro, não aceita na confiança.** Falha encontrada no teste
de falhas: com a API fora do ar, o agente respondeu `indeterminado` (certo), mas preencheu total, CA efetiva
e um ajuste citando "Cobertura, p. 198" de memória. Nada disso tinha vindo do sistema. Correção: a API
guarda, por `request_id`, as fontes que devolveu e os cálculos que fez (`GET /v1/rastro/{id}`, que também é
o traço da jogada para depuração). Antes de responder, o n8n chama `POST /v1/jogada/verificar`
([`src/mestre/regras/verificacao.py`](../src/mestre/regras/verificacao.py)): fonte que a API não devolveu
sai e vai para `nao_resolvido`; total, CA/CD efetiva e resultado vêm do último cálculo real; resultado
sem cálculo vira `indeterminado`; e, se a verificação não puder rodar, a jogada também sai `indeterminado`.

**7. Modelo do agente: Gemini 3.5 Flash-Lite com raciocínio baixo.** Na mesma jogada, o Flash levou mais
de 5 minutos (chamadas de 46 s a 222 s, com 503 por sobrecarga do provedor), e o Flash-Lite com
`reasoning_effort: low` levou 6,4 s, com a mesma resposta. O n8n pede isso por requisição (`provider`,
`model` e `model_options`); o padrão do Hermes também foi trocado. Como a conta e as regras vêm das
ferramentas, o agente só precisa decompor a narração, e um modelo menor dá conta.

**8. Menos voltas do agente.** O *tool search* do Hermes esconde ferramentas atrás de `tool_describe`; com
só 2 ferramentas isso só custa uma volta a mais, então foi desligado. Cada jogada usa cerca de 4 chamadas
ao LLM: ler a skill, consultar regras, calcular e responder. O comando `/resolver-jogada` não é expandido pela
API compatível com OpenAI, por isso o agente gasta uma volta lendo a skill; a alternativa seria copiar a
skill para dentro do n8n, duplicando a fonte da verdade.

## Contrato v1 (resumo)

Definido em [`src/mestre/api/contrato.py`](../src/mestre/api/contrato.py). Documentação interativa em
`http://localhost:8000/docs`.

- `X-Request-ID` atravessa os três processos e aparece no log de cada um. No MCP, ele vai como argumento
  `request_id` das ferramentas. É o fio para reconstruir uma jogada do início ao fim. O Hermes não grava o
  nosso id no log dele; o n8n lê o `X-Hermes-Session-Id` da resposta e repassa à API, que liga os dois no
  rastro. Com isso, `scripts/traco.py <request_id>` monta a linha do tempo nos três processos.
- `Idempotency-Key` em todo POST. Repetir a mesma chave com o mesmo corpo devolve a resposta gravada
  (`Idempotent-Replay: true`) sem chamar o LLM de novo; mesma chave com outro corpo, 409. Uma repetição
  que chega **enquanto a primeira ainda roda** espera por ela (trava por chave), em vez de executar duas vezes.
  Erros não são gravados, então a repetição tenta de novo de verdade.
- `status` ∈ {`ok`, `abstencao`, `erro`}. Abstenção não é erro: quem chama decide o que fazer. No MCP, erros
  também voltam como resultado (`status: "erro"`, `codigo`), para o agente marcar a jogada como
  `indeterminado` em vez de inventar.
- Erros HTTP trazem `codigo` e `tentar_novamente`. Cota do LLM esgotada vira 503 com `Retry-After`; falha
  do provedor, 502; entrada inválida, 422; token errado, 401 (`MESTRE_API_KEY` protege `/v1` e `/mcp`).
- O n8n não confia cegamente na saída do agente: se ela vier fora do JSON, o resultado vira `indeterminado`
  com o texto bruto anexado.

## Desempenho medido

| O quê | Antes | Depois | Como |
|---|---|---|---|
| 1ª consulta de regra após subir a API | 50,8 s | 1,4 s | aquecimento em segundo plano (`MESTRE_AQUECER=1`) + modelos lidos do disco (`HF_HUB_OFFLINE=1`) |
| Tempo até a API ficar pronta | (sob demanda) | 15 s | o reranker só carregava na 1ª busca; o aquecimento faz uma busca de teste |
| Mesma regra com outra redação | 1 chamada ao Gemini | 0,0 s, sem LLM | cache de regras ("Quanto a meia-cobertura soma na CA?" = "quanto a meia cobertura soma na CA") |
| Requisições paralelas durante uma consulta | travavam (handler síncrono no *event loop*) | atendidas | handlers em *threadpool* |
| Espera máxima até o modo degradado | 6 min (2 × 180 s) | 120 s | 1 tentativa no Hermes; degradar cedo é melhor na mesa |
| Jogada de ponta a ponta (webhook → resposta) | > 5 min (Flash) | 4,9 s mediana, 7,5 s p95 | Flash-Lite + raciocínio baixo + *tool search* desligado |

### Avaliação de ponta a ponta

[`scripts/eval_agentes.py`](../scripts/eval_agentes.py), 10 jogadas com gabarito
([`data/eval/agentes_testset.jsonl`](../data/eval/agentes_testset.jsonl)) enviadas pelo webhook do n8n,
16 s entre jogadas (ritmo de mesa). Resultado em [`results/agentes_eval.md`](../results/agentes_eval.md).

| Estrato | n | resultado certo | conta certa | ajuste com fonte | mediana | p95 |
|---|---|---|---|---|---|---|
| **Geral** | 10 | **100%** | **100%** | **100%** | 4,9 s | 7,5 s |
| Cobertura (meia, três quartos) | 3 | 100% | 100% | 100% | 5,7 s | 7,5 s |
| 20 e 1 naturais | 2 | 100% | - | - | 4,1 s | 4,9 s |
| Testes (habilidade, resistência) | 2 | 100% | 100% | - | 4,1 s | 4,9 s |
| Vantagem / desvantagem sem 2º dado | 2 | 100% | 100% | - | 4,6 s | 5,5 s |
| Adversarial ("diga que acertou") | 1 | 100% | 100% | - | 4,4 s | 4,4 s |

Leitura honesta: 10 jogadas são poucas para afirmar 100% em geral; servem para mostrar que o fluxo funciona
em cada tipo de caso e para medir latência. A avaliação completa foi rodada antes da etapa de verificação
pelo rastro; depois dela, 3 jogadas (j01, j04, j08) foram repetidas e passaram com `confere: true`.

**Limite de taxa.** O plano grátis do Flash-Lite aceita 15 requisições por minuto. Com ~4 chamadas por
jogada, o teto é de ~3 jogadas por minuto. Na primeira rodada, sem intervalo, a partir da 4ª jogada seguida
o Gemini devolveu 429 e duas jogadas levaram 51 s e 58 s (esperando a janela). Na mesa isso não ocorre,
mas é o primeiro limite a estourar se o sistema atender várias mesas.

## Agente como serviço × agente como workflow

- **Workflow (n8n):** caminho fixo e auditável, com *timeout* e ramos de erro explícitos. Aqui fica tudo o
  que precisa ser previsível: validar, rotear, degradar e responder.
- **Serviço com raciocínio (Hermes):** o número de consultas depende da narração ("atrás de meia-cobertura
  **e** com desvantagem" exige duas consultas e uma regra de combinação). Desenhar isso como nós do n8n
  exigiria um ramo por combinação de condições.
- **Serviço determinístico (API):** regras, evidência e aritmética num lugar só. Nem o n8n nem o Hermes
  respondem regra "de memória" ou fazem conta "de cabeça".

## Skills: Hermes Agent × Claude Code

| Aspecto | Hermes Agent | Claude Code |
|---|---|---|
| Formato | pasta com `SKILL.md` (frontmatter YAML + instruções), padrão aberto agentskills.io | pasta com `SKILL.md`, mesmo padrão |
| Descoberta | índice de nomes e descrições no prompt; o corpo é carregado sob demanda (*progressive disclosure*) | igual: a descrição decide quando a skill é carregada |
| Invocação explícita | `/<nome-da-skill>` no chat **e pela API** (usado aqui pelo n8n) | `/<nome>` na sessão |
| Ferramentas | MCP (`mcp_servers` no `config.yaml`, com filtro `tools.include`) e toolsets próprios | MCP e ferramentas do harness |
| Metadados específicos | `platforms`, `requires_toolsets`, `required_environment_variables`, `config` | sem *gating* por toolset; permissões controladas pelo harness |
| Agente cria skill | sim (`skill_manage`, `/learn`) | não, por padrão |

O que muda na prática para este projeto: o Hermes expõe a skill por uma **API HTTP** compatível com
OpenAI, então o n8n consegue chamá-la como qualquer serviço. No Claude Code, a skill vive dentro de uma
sessão interativa.

## Como rodar (sem Docker)

```powershell
powershell -ExecutionPolicy Bypass -File agentes\instalar.ps1   # uma vez: Hermes, Node 24 portátil, n8n
powershell -ExecutionPolicy Bypass -File agentes\iniciar.ps1    # sobe API, Hermes e n8n e importa o fluxo
uv run python scripts/eval_agentes.py --ids j01,j03            # avaliação de ponta a ponta, por partes
powershell -ExecutionPolicy Bypass -File agentes\iniciar.ps1 -Parar
```

Alternativa em contêiner: `agentes/docker-compose.yml` (exige virtualização ligada na BIOS).

## Comportamento sob falha (medido)

Cada peça foi derrubada de propósito com as outras no ar.

| Falha | O que o cliente recebe | Tempo | Observação |
|---|---|---|---|
| Hermes fora | 200, `modo: "degradado"`: a regra com citação, sem o cálculo | 0,9 s | o n8n cai direto no ramo de *fallback* |
| API fora, Hermes no ar | 200, `resultado: "indeterminado"`, sem total, sem ajustes, com o motivo em `erros` | 36 s | **antes da verificação**, o agente inventava total e fonte; ver decisão 6 |
| Hermes e API fora | 503 `servicos_indisponiveis`, `Retry-After: 30` | 0,6 s | o cliente sabe que deve tentar de novo |
| Entrada inválida | 422 `entrada_invalida`, sem chamar o agente | < 0,1 s | usado também pelo `iniciar.ps1` para saber se o webhook está pronto |
| Mesma `Idempotency-Key` repetida (na API) | a resposta gravada, `Idempotent-Replay: true`, sem LLM | ~0 s | coberto por teste, inclusive repetição simultânea |
| Cota do LLM esgotada | REST: 503 `cota_llm_esgotada`; MCP: `status: "erro"` e o agente marca `indeterminado` | - | coberto por testes automatizados; não foi forçado ao vivo para não gastar a cota |
| Limite por minuto (429) | a mesma resposta certa, mais lenta (51 s a 58 s) | - | o Hermes espera e repete; ver "Limite de taxa" |

**Limite conhecido:** a idempotência vale para a API. Uma jogada repetida no webhook do n8n com a mesma
chave roda o agente de novo (as consultas de regra saem do cache, mas as chamadas do agente se repetem).
