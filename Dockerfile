# Versão pública do Assistente de Mestre (v1.0): regras do SRD 5.2.1 com citação e abstenção.
# Construída e publicada no Google Cloud Run (ver deploy/README.md). Só CPU.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src HF_HOME=/models MESTRE_CORPUS=srd
WORKDIR /app

# PyTorch só de CPU (~200 MB, contra ~3 GB da versão com CUDA).
RUN pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cpu
COPY deploy/requirements-publico.txt .
RUN pip install -r requirements-publico.txt

# Código e dados públicos: só o corpus do SRD (CC-BY-4.0) e o glossário. Nada do Livro do Jogador.
COPY src/ src/
COPY data/processed/chunks_srd.jsonl data/processed/chunks_srd.jsonl
COPY data/vocab/glossario_pt_en.csv data/vocab/glossario_pt_en.csv

# Modelos e índice prontos dentro da imagem: o servidor não depende da rede para ligar.
RUN python -c "from mestre.rag.index import HybridIndex; from mestre.rag.ingest import load_chunks; \
idx = HybridIndex(load_chunks()); print(len(idx.search('half cover', k=3)), 'trechos ok')"
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1

# Cloud Run informa a porta em $PORT. Um worker: os limites de uso ficam em memória.
CMD exec uvicorn mestre.api.publico:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1
