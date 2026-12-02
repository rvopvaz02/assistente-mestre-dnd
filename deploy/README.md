# Publicação da versão pública (Google Cloud Run)

A versão pública responde regras do **SRD 5.2.1** (CC-BY-4.0) com citação e abstenção, transcreve voz
(Whisper), lê a foto da mesa, resolve jogadas com o agente embutido e expõe o MCP. Ela roda só em CPU, sem o
Livro do Jogador (ver `src/mestre/api/publico.py`).

## Pré-requisitos (uma vez)

1. **Projeto no Google Cloud** com cobrança ativada: https://console.cloud.google.com/
2. **Alerta de orçamento**: em *Faturamento > Orçamentos e alertas*, crie um orçamento baixo (ex.: US$ 5) com
   alertas a 50%, 90% e 100%. O Cloud Run tem cota mensal gratuita; com `--max-instances 1` e
   `--min-instances 0` o uso de uma demonstração fica dentro dela.
3. **Chave do Gemini como segredo**: em *Security > Secret Manager*, crie o segredo `GEMINI_API_KEY` com a chave.
   A chave nunca vai para o código nem para a imagem.
4. **gcloud CLI** instalado e autenticado: https://cloud.google.com/sdk/docs/install, depois `gcloud auth login`.

## Publicar

Na raiz do repositório (o `.gcloudignore` envia só o código, o corpus do SRD processado, o glossário e a lista de termos do Whisper):

```powershell
gcloud config set project SEU-PROJETO
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com
$sa = (gcloud projects describe SEU-PROJETO --format="value(projectNumber)") + "-compute@developer.gserviceaccount.com"
gcloud secrets add-iam-policy-binding GEMINI_API_KEY --member="serviceAccount:$sa" --role="roles/secretmanager.secretAccessor"
gcloud run deploy assistente-mestre --source . --region us-central1 --allow-unauthenticated `
  --cpu 4 --memory 8Gi --min-instances 0 --max-instances 1 --concurrency 4 --timeout 120 `
  --set-secrets GEMINI_API_KEY=GEMINI_API_KEY:latest
```

O comando devolve a URL pública (`https://assistente-mestre-….run.app`).

## Por que essas opções

| Opção | Motivo |
|---|---|
| `--cpu 4 --memory 8Gi` | embeddings, reranker e o Whisper `large-v3-turbo` em int8 (~3,3 GB em uso, pico de 4,3 GB ao carregar); mais vCPUs encurtam a transcrição. Na v1.0, sem voz, 2 vCPUs e 2 GiB bastavam |
| `--timeout 120` | cobre com folga o pior caso medido (áudio de 30 s na CPU, jogada com várias voltas do agente) |
| `--min-instances 0` | sem uso, nada roda e nada é cobrado; a 1ª pergunta depois de um tempo parado espera o contêiner ligar |
| `--max-instances 1` | teto de custo, e os limites de uso por pessoa e por dia ficam numa memória só |
| `--set-secrets` | a chave do Gemini vem do Secret Manager, não de variável escrita no comando |
