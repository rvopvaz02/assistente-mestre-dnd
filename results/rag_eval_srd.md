## Recuperação (Recall@k por estrato)

| Configuração | geral R@1 / R@3 / R@5 | rotineira R@1 / R@3 / R@5 | composta R@1 / R@3 / R@5 | adversarial R@1 / R@3 / R@5 |
|---|---|---|---|---|
| bm25 | 50.0% / 70.8% / 79.2% | 50.0% / 57.1% / 71.4% | 66.7% / 100.0% / 100.0% | 25.0% / 75.0% / 75.0% |
| denso | 62.5% / 79.2% / 79.2% | 64.3% / 85.7% / 85.7% | 66.7% / 66.7% / 66.7% | 50.0% / 75.0% / 75.0% |
| hibrido | 66.7% / 87.5% / 100.0% | 57.1% / 78.6% / 100.0% | 100.0% / 100.0% / 100.0% | 50.0% / 100.0% / 100.0% |
| hibrido+rerank | 75.0% / 91.7% / 100.0% | 71.4% / 92.9% / 100.0% | 83.3% / 83.3% / 100.0% | 75.0% / 100.0% / 100.0% |
| denso+rerank | 75.0% / 87.5% / 100.0% | 71.4% / 85.7% / 100.0% | 83.3% / 83.3% / 100.0% | 75.0% / 100.0% / 100.0% |

## Portão de abstenção (score do reranker)

Limiar calibrado no dev: **-2.315**

| Split | n | Abstenção correta | Respondeu quando devia | Acurácia balanceada |
|---|---|---|---|---|
| dev | 15 | 33.3% | 100.0% | 66.7% |
| teste | 15 | 66.7% | 91.7% | 79.2% |

## Ponta a ponta (`gemini-3.5-flash-lite`)



| Estrato | n | Acerto | Abstenção ok | Citou a evidência | Auditoria de citações | p50 (s) | p95 (s) |
|---|---|---|---|---|---|---|---|
| geral | 30 | 93.3% | 96.7% | 100.0% | 8.0% | 0.885 | 1.789 |
| rotineira | 14 | 92.9% | 92.9% | 100.0% | 11.5% | 1.162 | 2.109 |
| composta | 6 | 83.3% | 100.0% | 100.0% | 5.5% | 1.006 | 1.789 |
| negativa | 6 | 100.0% | 100.0% | - | - | 0.398 | 1.114 |
| adversarial | 4 | 100.0% | 100.0% | 100.0% | 0.0% | 0.818 | 1.108 |
