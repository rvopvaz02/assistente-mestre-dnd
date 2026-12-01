"""Armazenamento de respostas por Idempotency-Key (SQLite, sobrevive a reinício da API).

Por que importa aqui: o n8n repete chamadas quando dá timeout. Sem idempotência, uma repetição
poderia registrar a mesma jogada duas vezes no log da sessão ou gastar duas chamadas de LLM.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path


class IdempotencyStore:
    def __init__(self, path: Path, ttl_s: int = 24 * 3600):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        self.ttl_s = ttl_s
        with self._lock:
            self._db.execute("""CREATE TABLE IF NOT EXISTS respostas (
                chave TEXT PRIMARY KEY, rota TEXT, corpo_hash TEXT, status_http INTEGER,
                resposta TEXT, criado REAL)""")
            self._db.commit()

    @staticmethod
    def body_hash(body: bytes) -> str:
        return hashlib.sha256(body).hexdigest()

    def get(self, key: str, route: str, body_hash: str) -> tuple[str, int, dict] | None:
        """None = chave nova. ('replay', http, resp) = mesma chamada. ('conflito', 409, {}) = corpo diferente."""
        with self._lock:
            row = self._db.execute("SELECT rota, corpo_hash, status_http, resposta, criado FROM respostas "
                                   "WHERE chave = ?", (key,)).fetchone()
        if not row or time.time() - row[4] > self.ttl_s:
            return None
        if row[0] != route or row[1] != body_hash:
            return ("conflito", 409, {})
        return ("replay", row[2], json.loads(row[3]))

    def put(self, key: str, route: str, body_hash: str, status_http: int, response: dict) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO respostas VALUES (?, ?, ?, ?, ?, ?)",
                             (key, route, body_hash, status_http, json.dumps(response, ensure_ascii=False), time.time()))
            self._db.commit()
