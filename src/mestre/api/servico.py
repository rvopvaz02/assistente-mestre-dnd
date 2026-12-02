"""Lógica compartilhada pelas duas portas da API: REST (/v1, usada pelo n8n) e MCP (/mcp, usada pelo Hermes).

Uma regra só existe aqui; as portas só traduzem formato. Assim o n8n e o agente recebem exatamente a
mesma resposta, com a mesma citação, abstenção e cache.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
import unicodedata
from functools import cached_property
from pathlib import Path

from mestre import config
from mestre.api.contrato import Fonte, PerguntaOut
from mestre.regras.verificacao import Rastro


_TRAVA_CARGA = threading.RLock()


def _uma_vez(nome: str):
    """cached_property com trava: um componente pesado é construído uma vez só, mesmo com threads simultâneas.

    Falha encontrada na publicação: o aquecimento em segundo plano e a 1ª pergunta construíram o índice ao
    mesmo tempo. Resultado: duas cópias de cada modelo (estouro de 2 GiB de memória) e o ChromaDB aberto por
    duas threads (KeyError / "Could not connect to tenant"). O cached_property do Python não tem trava.
    """

    def decorador(fabrica):
        def construir(self):
            with _TRAVA_CARGA:
                if nome in self.__dict__:  # outra thread construiu enquanto esta esperava
                    return self.__dict__[nome]
                valor = fabrica(self)
                self.__dict__[nome] = valor
                return valor

        construir.__name__ = nome
        return cached_property(construir)

    return decorador


class Components:
    """Carregamento preguiçoso: a API sobe rápido e cada componente só pesa quando é usado.
    Testes substituem os atributos por objetos falsos."""

    @cached_property
    def llm(self):
        from mestre.llm import GeminiLLM

        return GeminiLLM()

    @_uma_vez("assistant")
    def assistant(self):
        from mestre.rag.answer import RulesAssistant
        from mestre.rag.index import HybridIndex
        from mestre.rag.ingest import load_chunks

        return RulesAssistant(HybridIndex(load_chunks()), self.llm)

    @_uma_vez("transcriber")
    def transcriber(self):
        from mestre.asr.transcriber import Transcriber

        return Transcriber()

    @cached_property
    def vision_llm(self):
        return self.llm


def normalizar(pergunta: str) -> str:
    """Chave de cache tolerante a caixa, acento, pontuação e espaços ("Meia-cobertura?" == "meia cobertura")."""
    s = unicodedata.normalize("NFKD", pergunta.lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return " ".join(re.findall(r"[a-z0-9]+", s))


def impressao_digital() -> str:
    """Tudo o que muda a resposta: índice, modelo, prompt e limiar. Mudou qualquer um, o cache antigo deixa de valer."""
    from mestre.rag.answer import SYSTEM

    st = config.CHUNKS_PATH.stat() if config.CHUNKS_PATH.exists() else None
    partes = [str(st.st_size if st else 0), str(st.st_mtime_ns if st else 0), config.GEMINI_MODEL,
              str(config.ABSTAIN_THRESHOLD), SYSTEM]
    return hashlib.sha256("|".join(partes).encode()).hexdigest()[:16]


class RespostaCache:
    """Cache de respostas de regra (SQLite).

    Por que: na mesa, as mesmas regras voltam o tempo todo (cobertura, vantagem, caído). Sem cache, cada
    jogada gasta chamadas do LLM na cota diária. Diferente da idempotência (mesma requisição repetida),
    aqui duas requisições diferentes com a mesma pergunta normalizada reaproveitam a resposta.
    Só respostas `ok` e `abstencao` são guardadas; erros nunca.
    """

    def __init__(self, path: Path, ttl_s: int = 7 * 24 * 3600):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        self.ttl_s = ttl_s
        with self._lock:
            self._db.execute("CREATE TABLE IF NOT EXISTS cache (chave TEXT PRIMARY KEY, resposta TEXT, criado REAL)")
            self._db.commit()

    @staticmethod
    def chave(pergunta: str, perfil: str, digital: str) -> str:
        return hashlib.sha256(f"{normalizar(pergunta)}|{perfil}|{digital}".encode()).hexdigest()

    def get(self, chave: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT resposta, criado FROM cache WHERE chave = ?", (chave,)).fetchone()
        if not row or time.time() - row[1] > self.ttl_s:
            return None
        return json.loads(row[0])

    def put(self, chave: str, resposta: dict) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?)",
                             (chave, json.dumps(resposta, ensure_ascii=False), time.time()))
            self._db.commit()


class Servico:
    def __init__(self, comp: Components | None = None, cache: RespostaCache | None = None):
        self.comp = comp or Components()
        self.cache = cache or RespostaCache(config.DATA_DIR / "processed" / "respostas_cache.sqlite")
        self.rastro = Rastro()  # o que a API devolveu em cada jogada: base da verificação da saída do agente

    def perguntar(self, pergunta: str, perfil: str, rid: str) -> dict:
        """Resposta de regra no formato PerguntaOut. Exceções (cota, provedor) sobem para quem chamou."""
        t0 = time.perf_counter()
        chave = RespostaCache.chave(pergunta, perfil, impressao_digital())
        hit = self.cache.get(chave)
        if hit is not None:
            out = {**hit, "request_id": rid, "latencia_s": round(time.perf_counter() - t0, 3), "cache": True,
                   "tokens": {}}
            self.rastro.consulta(rid, pergunta, out)
            return out
        a = self.comp.assistant.ask(pergunta, perfil=perfil)
        fontes = [Fonte(ref=i, citacao=a.trechos[i - 1].chunk.citation(), modalidade=a.trechos[i - 1].chunk.modalidade)
                  for i in a.citacoes if 0 < i <= len(a.trechos)]
        out = PerguntaOut(request_id=rid, status="abstencao" if a.abstencao else "ok", resposta=a.texto,
                          motivo=a.motivo, fontes=fontes, latencia_s=round(a.latencia_s, 3),
                          tokens={"entrada": a.tokens_entrada, "saida": a.tokens_saida}).model_dump()
        self.cache.put(chave, out)
        self.rastro.consulta(rid, pergunta, out)
        return out

    def calcular(self, rid: str, acao, dados_d20, alvo, bonus, ajustes_alvo, modo) -> dict:
        from mestre.regras.jogada import calcular_jogada

        r = calcular_jogada(acao, dados_d20, alvo, bonus, ajustes_alvo, modo).to_dict()
        self.rastro.calculo(rid, r)
        return {"request_id": rid, **r}
