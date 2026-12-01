## Só prompt × RAG (`gemini-3.5-flash-lite`, 44 perguntas estratificadas)


| Estrato | n | Acerto só prompt | Acerto com RAG | Abstenção ok só prompt | Abstenção ok com RAG | p50 só prompt | p50 com RAG |
|---|---|---|---|---|---|---|---|
| geral | 44 | 59.1% | 95.5% | 70.5% | 95.5% | 0.772 s | 1.191 s |
| rotineira | 16 | 87.5% | 93.8% | 100.0% | 93.8% | 0.877 s | 1.195 s |
| composta | 10 | 60.0% | 100.0% | 90.0% | 100.0% | 0.812 s | 1.312 s |
| negativa | 10 | 10.0% | 90.0% | 10.0% | 90.0% | 0.714 s | 0.45 s |
| adversarial | 8 | 62.5% | 100.0% | 62.5% | 100.0% | 0.654 s | 1.168 s |
