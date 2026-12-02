"""Configuração central. Tudo pode ser sobrescrito por variáveis de ambiente ou pelo arquivo .env."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


DATA_DIR = ROOT / "data"
RESULTS_DIR = ROOT / "results"

# --- LLM (Gemini) ---
GEMINI_MODEL = _env("GEMINI_MODEL", "gemini-3.5-flash-lite")  # respostas em tempo real
# Leitura visual das páginas: roda uma vez, offline, com cache. Trocamos latência por qualidade.
VISION_PAGES_MODEL = _env("VISION_PAGES_MODEL", "gemini-3.5-flash")

# --- Voz ---
WHISPER_MODEL = _env("WHISPER_MODEL", "large-v3-turbo")
WHISPER_DEVICE = _env("WHISPER_DEVICE", "auto")  # auto | cuda | cpu
TTS_VOICE = _env("TTS_VOICE", "pt-BR-AntonioNeural")
VOCAB_TERMS = DATA_DIR / "vocab" / "termos_dnd.txt"
VOCAB_CORRECTIONS = DATA_DIR / "vocab" / "correcoes.csv"
AUDIO_DIR = DATA_DIR / "audio"

# --- RAG ---
# Qual corpus usar: "phb" = Livro do Jogador (protegido, só local) | "srd" = SRD 5.2.1 (CC-BY-4.0, versão pública).
# Cada corpus tem manifesto, trechos e índice separados: nada do livro protegido entra na versão pública.
CORPUS = _env("MESTRE_CORPUS", "phb")
SUFIXO = "" if CORPUS == "phb" else f"_{CORPUS}"  # separa arquivos de dados e de resultados por corpus
CORPUS_MANIFEST = DATA_DIR / "corpus" / f"manifest{SUFIXO}.json"
CHUNKS_PATH = DATA_DIR / "processed" / f"chunks{SUFIXO}.jsonl"
CHROMA_DIR = DATA_DIR / "processed" / f"chroma{SUFIXO}"
EMBED_MODEL = _env("EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
# Na versão pública (SRD, servidor só com CPU) o bge-reranker-v2-m3 (568M) leva ~29 s por busca em 2 vCPUs;
# o mmarco-mMiniLMv2-L12 (118M) leva ~2,9 s, com recall@5 igual (100%) e recall@1 de 75% contra 79%.
RERANK_MODEL = _env("RERANK_MODEL", "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1" if CORPUS == "srd"
                    else "BAAI/bge-reranker-v2-m3")
CHUNK_MAX_CHARS = int(_env("CHUNK_MAX_CHARS", "1200"))
# Busca de produção: híbrida (BM25 + denso) + reranker. No SRD (texto em inglês, pergunta em português) o
# BM25 sozinho não casa palavras entre idiomas (recall@5 de 8%); com a expansão pelo glossário PT -> EN
# ele volta a contribuir e a híbrida é a melhor configuração (ver results/rag_eval_srd*.md).
SEARCH_MODE = _env("SEARCH_MODE", "hybrid")
# Expansão da consulta com o glossário PT -> EN (src/mestre/rag/glossario.py): só faz sentido no SRD.
EXPANDIR_CONSULTA = _env("EXPANDIR_CONSULTA", "1" if CORPUS == "srd" else "0") == "1"
# Limiar do portão de abstenção (score do reranker, 0..1). Calibrado em scripts/eval_rag.py no split "dev".
# No SRD o reranker é outro e dá notas em outra escala (logits): limiar calibrado no dev do SRD.
ABSTAIN_THRESHOLD = float(_env("ABSTAIN_THRESHOLD", "-2.315" if CORPUS == "srd" else "0.017"))
