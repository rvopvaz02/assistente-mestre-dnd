## Recuperação (Recall@k por estrato)

| Configuração | geral R@1 / R@3 / R@5 | rotineira R@1 / R@3 / R@5 | composta R@1 / R@3 / R@5 | adversarial R@1 / R@3 / R@5 |
|---|---|---|---|---|
| bm25 | 50.0% / 70.8% / 79.2% | 50.0% / 57.1% / 71.4% | 66.7% / 100.0% / 100.0% | 25.0% / 75.0% / 75.0% |
| denso | 62.5% / 79.2% / 79.2% | 64.3% / 85.7% / 85.7% | 66.7% / 66.7% / 66.7% | 50.0% / 75.0% / 75.0% |
| hibrido | 66.7% / 87.5% / 100.0% | 57.1% / 78.6% / 100.0% | 100.0% / 100.0% / 100.0% | 50.0% / 100.0% / 100.0% |
| hibrido+rerank | 79.2% / 100.0% / 100.0% | 78.6% / 100.0% / 100.0% | 83.3% / 100.0% / 100.0% | 75.0% / 100.0% / 100.0% |
| denso+rerank | 75.0% / 100.0% / 100.0% | 71.4% / 100.0% / 100.0% | 83.3% / 100.0% / 100.0% | 75.0% / 100.0% / 100.0% |

## Portão de abstenção (score do reranker)

Limiar calibrado no dev: **0.0332**

| Split | n | Abstenção correta | Respondeu quando devia | Acurácia balanceada |
|---|---|---|---|---|
| dev | 15 | 66.7% | 100.0% | 83.3% |
| teste | 15 | 66.7% | 83.3% | 75.0% |

## Ponta a ponta (`gemini-3.5-flash-lite`)



| Estrato | n | Acerto | Abstenção ok | Citou a evidência | Auditoria de citações | p50 (s) | p95 (s) |
|---|---|---|---|---|---|---|---|
| geral | 30 | 86.7% | 93.3% | 100.0% | 15.2% | 1.133 | 1.38 |
| rotineira | 14 | 85.7% | 92.9% | 100.0% | 23.1% | 1.183 | 1.38 |
| composta | 6 | 83.3% | 100.0% | 100.0% | 5.5% | 1.195 | 1.311 |
| negativa | 6 | 100.0% | 100.0% | - | - | 0.474 | 1.655 |
| adversarial | 4 | 75.0% | 75.0% | 100.0% | 0.0% | 1.107 | 1.271 |
