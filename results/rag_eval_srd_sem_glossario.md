## Recuperação (Recall@k por estrato)

| Configuração | geral R@1 / R@3 / R@5 | rotineira R@1 / R@3 / R@5 | composta R@1 / R@3 / R@5 | adversarial R@1 / R@3 / R@5 |
|---|---|---|---|---|
| bm25 | 4.2% / 8.3% / 8.3% | 7.1% / 14.3% / 14.3% | 0.0% / 0.0% / 0.0% | 0.0% / 0.0% / 0.0% |
| denso | 54.2% / 70.8% / 75.0% | 50.0% / 78.6% / 85.7% | 66.7% / 66.7% / 66.7% | 50.0% / 50.0% / 50.0% |
| hibrido | 12.5% / 29.2% / 58.3% | 21.4% / 35.7% / 64.3% | 0.0% / 33.3% / 50.0% | 0.0% / 0.0% / 50.0% |
| hibrido+rerank | 66.7% / 87.5% / 91.7% | 64.3% / 85.7% / 92.9% | 83.3% / 100.0% / 100.0% | 50.0% / 75.0% / 75.0% |
| denso+rerank | 66.7% / 91.7% / 91.7% | 50.0% / 85.7% / 85.7% | 83.3% / 100.0% / 100.0% | 100.0% / 100.0% / 100.0% |

## Portão de abstenção (score do reranker)

Limiar calibrado no dev: **0.0001**

| Split | n | Abstenção correta | Respondeu quando devia | Acurácia balanceada |
|---|---|---|---|---|
| dev | 15 | 0.0% | 100.0% | 50.0% |
| teste | 15 | 66.7% | 100.0% | 83.3% |
