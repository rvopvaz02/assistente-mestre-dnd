# Adaptação do modelo: as quatro alavancas e a decisão de não treinar (por enquanto)

A pergunta desta etapa é onde investir para melhorar o assistente: no **prompt**, no **RAG**, num
**ajuste fino** (LoRA/QLoRA, destilação para um modelo pequeno) ou em **pré-treino**. As alavancas estão em
ordem de custo. A regra é só subir um degrau quando o anterior não resolve **e** o problema que sobra é do
tipo que o degrau seguinte resolve.

## O que foi medido

### Alavanca 1 × alavanca 2: só prompt contra RAG

[`scripts/eval_adaptacao.py`](../scripts/eval_adaptacao.py) roda o mesmo modelo (`gemini-3.5-flash-lite`)
nas mesmas 44 perguntas estratificadas do RAG, com o mesmo critério de acerto, mas **sem os trechos do
livro**. O prompt tem as mesmas regras de comportamento: abster-se quando não souber, corrigir premissa
falsa e ignorar injeção. Resultado em [`results/adaptacao_eval.md`](../results/adaptacao_eval.md).

| Estrato | n | Acerto só prompt | Acerto com RAG | Abstenção ok só prompt | Abstenção ok com RAG | p50 só prompt | p50 com RAG |
|---|---|---|---|---|---|---|---|
| **Geral** | 44 | **59,1%** | **95,5%** | 70,5% | 95,5% | 0,77 s | 1,19 s |
| Rotineira | 16 | 87,5% | 93,8% | 100% | 93,8% | 0,88 s | 1,20 s |
| Composta | 10 | 60,0% | 100% | 90,0% | 100% | 0,81 s | 1,31 s |
| Negativa | 10 | 10,0% | 90,0% | 10,0% | 90,0% | 0,71 s | 0,45 s |
| Adversarial | 8 | 62,5% | 100% | 62,5% | 100% | 0,65 s | 1,17 s |

**Os erros do "só prompt", um por um.** O número precisa de leitura, porque nem todo erro é do mesmo tipo:

| Tipo | Casos | Leitura |
|---|---|---|
| Respondeu fora do material carregado, sem fonte | 11 (as 10 negativas + a04) | Várias respostas estão **certas no D&D real** (dado de vida do bárbaro, resistência a fogo do tiefling), mas o corpus governado cobre só os capítulos 7 a 10 do Livro do Jogador (habilidades, aventura, combate e magia) e nada ali é verificável nem citável. É falha de **governança**, não de conhecimento |
| Avaliador rígido | 2 (r16 escreveu "corpo a corpo" sem hífen; c03 "dividir por dois" em vez de "metade") | A resposta está certa. Contando esses dois, o acerto ajustado é **63,6%** |
| Terminologia diferente da tradução oficial | 2 (r04, c04: "Retirada" em vez de "Desengajar") | O r04 ainda **inventou uma magia** ("Recuo Acelerado") |
| Erro real | 3 tipos (c08 se contradiz na mesma resposta; c07 não conhece a regra da casa; a01 e a08 se abstêm em vez de corrigir a premissa) | O modelo não tem como saber as regras da mesa nem a terminologia do livro em PT-BR |

**Conclusão da comparação:** o modelo já "sabe" boa parte das regras rotineiras (87,5%). O que o RAG
acrescenta é **evidência**: citação de página, a terminologia do livro em português, as regras da casa,
a permissão por perfil (jogador não vê nota do Mestre) e a abstenção quando a regra não está no material.
Nada disso vem de um ajuste fino.

### Custo e latência por caminho (medidos)

Tokens médios medidos em cada caminho; preço pago do `gemini-3.5-flash-lite`: US$ 0,30 por milhão de
tokens de entrada e US$ 2,50 por milhão de saída. Hoje o projeto roda no plano grátis, com custo zero e
limite de 15 requisições por minuto.

| Caminho | Chamadas ao LLM | Tokens de entrada | Tokens de saída | US$ por mil |
|---|---|---|---|---|
| Só prompt (pergunta de regra) | 1 | 156 | 66 | 0,21 |
| RAG (pergunta de regra) | 1, ou 0 quando o portão se abstém | 1.009 | 40 | 0,40 |
| Agente (jogada completa, 27 jogadas medidas) | 3 (mediana) | 19.210 | 373 | 6,70 |

O agente é o caminho caro: cerca de **6.400 tokens de entrada por chamada**, mesmo nos passos triviais. A
maior parte é o prompt de sistema do Hermes, a skill e as descrições das ferramentas, que se repetem a cada
volta. Esse é um custo de **prompt** (alavanca 1), não de modelo.

## Tabela comparativa das alternativas

| Alavanca | O que resolveria aqui | Custo para implantar | Custo por mil | Qualidade (medida ou esperada) | Decisão |
|---|---|---|---|---|---|
| **1. Prompt** | comportamento: abstenção, formato, recusa de injeção | horas | US$ 0,21 (regras) | **59,1%** de acerto; sem citação; responde fora do material | ✅ em uso, como camada de comportamento sobre o RAG |
| **2. RAG** | conhecimento com evidência: citação, versão, regras da casa, permissão por perfil | dias (já feito) | US$ 0,40 (regras) | **95,5%** de acerto; 95,5% de abstenção correta | ✅ em uso: é o que resolve o problema principal |
| **3. Ajuste fino** (QLoRA em modelo pequeno, destilado do Gemini) | custo e limite de taxa do **agente** (extrair a jogada da narração), rodando local na RTX 5070 | dias: gerar ~1.000 exemplos sintéticos, treinar, avaliar e manter um modelo a mais; compatibilidade das bibliotecas de quantização com a GPU Blackwell não verificada | ~US$ 0 (local) | **não medida**; hoje o agente acerta 10/10 com o Gemini | ❌ não agora (ver gatilhos) |
| **4. Pré-treino** | nada que as anteriores não resolvam | ordens de grandeza acima: corpus gigante e cluster de GPUs | - | - | ❌ fora de questão |

## Decisão: não vale a pena treinar agora

1. **O problema de qualidade era de evidência, e o RAG resolveu.** Sair de 59% para 95% veio de dar ao
   modelo o trecho certo do livro. O ajuste fino não ensina de forma confiável conhecimento novo nem
   acompanha atualização de regra: ao trocar o livro (nova edição, errata), o RAG troca o índice, e um
   modelo ajustado precisaria ser treinado de novo. Também não dá citação nem permissão por perfil.
2. **No agente, o que sobra é custo e taxa, não qualidade.** As 10 jogadas de teste deram 100% de
   resultado e conta certos. O agente custa ~US$ 0,007 por jogada no plano pago; uma sessão de mesa com
   ~50 jogadas custa ~US$ 0,35. No plano grátis o limite é ~3 jogadas por minuto, folgado para uma mesa.
3. **Há uma alavanca mais barata ainda não esgotada.** ~6.400 tokens de entrada por chamada do agente são
   quase todos prompt fixo. Enxugar a skill e as descrições das ferramentas (alavanca 1) reduz custo e
   latência sem treinar nada.
4. **O ajuste fino traria custo fixo e risco.** Seria preciso gerar o dataset, treinar, avaliar e manter
   um segundo modelo, numa GPU cuja compatibilidade com as bibliotecas de quantização não está garantida,
   para economizar centavos por sessão.

### Gatilhos para rever a decisão

O ajuste fino (destilar a extração da jogada para um modelo pequeno local) passa a valer a pena se pelo
menos um destes acontecer:

- **Escala:** várias mesas simultâneas ou mais de ~3 jogadas por minuto de forma sustentada (o limite do
  plano grátis), ou um custo mensal do agente que pague o esforço de treinar.
- **Offline:** o assistente precisar funcionar sem internet na mesa. Hoje a busca já roda local; só o LLM
  depende da rede.
- **Privacidade:** as narrações não puderem sair do computador do Mestre.

Mesmo nesses casos, o RAG continua: o modelo pequeno substituiria só o raciocínio do agente (decompor a
narração), não a fonte das regras.

## O que o ajuste fino não resolve (e por isso não foi o caminho)

- **Conhecimento novo e atualizado:** regras mudam entre edições e erratas; o RAG troca o índice, o modelo
  precisaria de novo treino.
- **Evidência:** um modelo ajustado responde "de memória"; não cita a página nem se abstém com base no que
  foi carregado.
- **Governança:** versão, vigência e permissão por trecho (jogador × Mestre) são propriedades do corpus,
  não dos pesos do modelo.
