"""Expansão da consulta com um glossário PT -> EN de termos do jogo (para o corpus do SRD, em inglês).

Problema medido: com a pergunta em português e o texto em inglês, o BM25 não casa palavras entre idiomas
(recall@5 de 8%) e até o reranker multilíngue dá pontuação quase zero para "meia-cobertura" contra
"Half Cover". A expansão acrescenta à consulta os termos oficiais em inglês dos conceitos de jogo citados:
"Quanto a meia-cobertura soma na CA?" -> "... (half cover; armor class)". É determinística e não gasta LLM.

O glossário (data/vocab/glossario_pt_en.csv) foi montado a partir dos verbetes do Rules Glossary do SRD,
não das perguntas de teste, para não ajustar o sistema ao conjunto de avaliação.
"""

from __future__ import annotations

import csv
import re
import unicodedata
from functools import lru_cache

from mestre import config

GLOSSARIO = config.DATA_DIR / "vocab" / "glossario_pt_en.csv"


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(ch for ch in s if not unicodedata.combining(ch)).replace("-", " ")


@lru_cache(maxsize=1)
def _termos() -> list[tuple[re.Pattern, str]]:
    if not GLOSSARIO.exists():
        return []
    with GLOSSARIO.open(encoding="utf-8") as f:
        pares = [(r["pt"], r["en"]) for r in csv.DictReader(f)]
    # Mais longos primeiro: "pontos de vida temporários" antes de "pontos de vida".
    pares.sort(key=lambda p: -len(p[0]))
    return [(re.compile(rf"(?<!\w){re.escape(_norm(pt))}(?!\w)"), en) for pt, en in pares]


def expandir(consulta: str) -> str:
    """Acrescenta os termos em inglês dos conceitos encontrados. Sem termos conhecidos, devolve igual."""
    alvo, achados = _norm(consulta), []
    for padrao, en in _termos():
        if padrao.search(alvo):
            alvo = padrao.sub(" ", alvo)  # um termo longo consome o curto contido nele
            if en not in achados:
                achados.append(en)
    return f"{consulta} ({'; '.join(achados)})" if achados else consulta
