"""Versão pública do assistente: o mesmo que a versão local, sobre o SRD 5.2.1 (CC-BY-4.0).

Rodar local:  MESTRE_CORPUS=srd uv run uvicorn mestre.api.publico:app --port 8080
Em produção:  Dockerfile na raiz (Google Cloud Run, só CPU).

O que tem (igual à versão local):
- Pergunta de regra com citação e abstenção (/v1/perguntar) e conta da jogada (/v1/jogada/calcular).
- Voz: gravar pelo microfone na página -> /v1/transcrever, com o mesmo Whisper large-v3-turbo avaliado no TCC
  (aqui em CPU, int8). O áudio é transcrito neste servidor e apagado em seguida; não vai para terceiros.
- Foto da mesa (/v1/mesa): dados rolados lidos pelo Gemini com visão.
- Resolver jogada (/v1/jogada/resolver): o agente com as mesmas ferramentas e a mesma verificação do fluxo
  n8n + Hermes, embutido na API (ver mestre/regras/agente.py).
- MCP (/mcp): as mesmas ferramentas consultar_regra e calcular_jogada, para qualquer agente.

O que continua diferente (e por quê):
- O Livro do Jogador: material protegido. A versão pública usa só o SRD 5.2.1, sob CC-BY-4.0.
- Rastro e verificação avulsa (/v1/rastro, /v1/jogada/verificar): são encanamento interno do agente, e o rastro
  mostraria as perguntas de outras pessoas. A verificação roda dentro de /v1/jogada/resolver.
- Perfil "mestre": a versão pública responde sempre como "jogadores".

Proteções de uma URL aberta (a chave do Gemini é do autor):
- Por pessoa (IP): no máximo LIMITE_MIN pedidos por minuto e LIMITE_DIA por dia, somando todas as rotas.
- Global: no máximo TETO_LLM_DIA chamadas ao LLM por dia (cada volta do agente conta). O cache não conta.
- Pergunta com até 300 caracteres; áudio de até MAX_AUDIO_S segundos; foto de até 8 MB; uma transcrição por vez.
- No Cloud Run, uma instância só (os contadores ficam em memória).
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field

from mestre import __version__, config
from mestre.api.contrato import Erro, JogadaIn, ResolverIn
from mestre.api.mcp_server import criar_mcp
from mestre.api.pagina import pagina as montar_pagina
from mestre.api.servico import EntradaInvalida, RespostaCache, Servico, impressao_digital
from mestre.llm import QuotaExhausted

log = logging.getLogger("mestre.publico")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

LIMITE_MIN = int(os.getenv("LIMITE_MIN", "10"))
LIMITE_DIA = int(os.getenv("LIMITE_DIA", "60"))
TETO_LLM_DIA = int(os.getenv("TETO_LLM_DIA", "300"))
MAX_AUDIO_S = int(os.getenv("MAX_AUDIO_S", "30"))
MAX_AUDIO_BYTES = 5 * 1024 * 1024
MAX_FOTO_BYTES = 8 * 1024 * 1024
ATRIBUICAO = ('This work includes material from the System Reference Document 5.2.1 ("SRD 5.2.1") by Wizards of '
              'the Coast LLC, available at https://www.dndbeyond.com/srd. The SRD 5.2.1 is licensed under the '
              'Creative Commons Attribution 4.0 International License, available at '
              'https://creativecommons.org/licenses/by/4.0/legalcode.')


class PerguntaPublica(BaseModel):
    pergunta: str = Field(min_length=3, max_length=300)


class Limitador:
    """Contadores em memória: por IP (minuto e dia) e o teto global diário de chamadas ao LLM."""

    def __init__(self):
        self._lock = threading.Lock()
        self._min: dict[str, deque] = defaultdict(deque)
        self._dia: dict[str, int] = defaultdict(int)
        self._llm = 0
        self._hoje = date.today()

    def _virar_dia(self):
        if date.today() != self._hoje:
            self._hoje, self._llm = date.today(), 0
            self._dia.clear()

    def pessoa(self, ip: str) -> str | None:
        """None se pode; senão a mensagem de limite."""
        agora = time.time()
        with self._lock:
            self._virar_dia()
            fila = self._min[ip]
            while fila and agora - fila[0] > 60:
                fila.popleft()
            if len(fila) >= LIMITE_MIN:
                return f"Limite de {LIMITE_MIN} pedidos por minuto. Espere um pouco."
            if self._dia[ip] >= LIMITE_DIA:
                return f"Limite de {LIMITE_DIA} pedidos por dia nesta demonstração."
            fila.append(agora)
            self._dia[ip] += 1
        return None

    def reservar_llm(self) -> bool:
        with self._lock:
            self._virar_dia()
            if self._llm >= TETO_LLM_DIA:
                return False
            self._llm += 1
            return True

    def estado(self) -> dict:
        with self._lock:
            self._virar_dia()
            return {"chamadas_llm_hoje": self._llm, "teto_llm_dia": TETO_LLM_DIA}


class TetoDiario(QuotaExhausted):
    """O teto diário de chamadas ao LLM da demonstração foi atingido."""


class ServicoPublico(Servico):
    """O mesmo Servico, com o teto diário dentro dele: vale para REST, MCP e o agente, sem depender da rota."""

    def __init__(self, limites_fn, **kw):
        super().__init__(**kw)
        self._limites = limites_fn  # função, para os testes poderem trocar o Limitador

    def reservar_llm(self) -> None:
        if not self._limites().reservar_llm():
            raise TetoDiario("A demonstração atingiu o limite diário de uso. Volte amanhã.")

    def perguntar(self, pergunta: str, perfil: str, rid: str) -> dict:
        if self.cache.get(RespostaCache.chave(pergunta, perfil, impressao_digital())) is None:
            self.reservar_llm()
        return super().perguntar(pergunta, perfil, rid)

    def ler_mesa(self, data: bytes, sufixo: str, rid: str) -> dict:
        self.reservar_llm()
        return super().ler_mesa(data, sufixo, rid)

    def resolver_jogada(self, texto, rolagem, rid, antes_de_chamar=None) -> dict:
        return super().resolver_jogada(texto, rolagem, rid, antes_de_chamar=self.reservar_llm)


_mcp = criar_mcp(lambda: app.state.servico)
# Proteção contra DNS rebinding do MCP: só aceita o Host desta demonstração (e o local, para testes).
_hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"] + [h.strip() for h in os.getenv(
    "MESTRE_MCP_HOSTS", "assistente-mestre-dnd-652909036245.us-central1.run.app").split(",") if h.strip()]
_mcp_app = _mcp.streamable_http_app(json_response=True, stateless_http=True,
                                    transport_security=TransportSecuritySettings(allowed_hosts=_hosts))
_uma_transcricao = threading.Semaphore(1)  # Whisper em CPU: duas ao mesmo tempo deixariam as duas lentas


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Aquecimento SÍNCRONO, antes de aceitar requisições. No Cloud Run com cobrança por requisição, a CPU fica
    # limitada fora das requisições: um aquecimento em segundo plano quase não anda (ficou 4 min "aquecendo")
    # e ainda disputou com a 1ª pergunta. Durante a subida o contêiner tem CPU cheia, e o servidor só passa a
    # escutar a porta quando o índice (e o Whisper) estão prontos.
    if os.getenv("MESTRE_AQUECER", "1") == "1":
        t0 = time.perf_counter()
        await run_in_threadpool(lambda: _app.state.servico.comp.assistant.index.search("aquecimento", k=1))
        log.info("índice do SRD pronto em %.1fs", time.perf_counter() - t0)
        if os.getenv("MESTRE_VOZ", "1") == "1":
            t0 = time.perf_counter()
            await run_in_threadpool(lambda: _app.state.servico.comp.transcriber)
            log.info("Whisper pronto em %.1fs", time.perf_counter() - t0)
    _app.state.pronto = True
    # O app MCP montado não roda o próprio lifespan; quem abre o gerenciador de sessões é a API.
    async with _mcp.session_manager.run():
        yield


app = FastAPI(title="Assistente de Mestre D&D — demo pública", version=__version__, lifespan=lifespan,
              description="Regras do SRD 5.2.1 (CC-BY-4.0) com citação e abstenção, voz, foto da mesa e "
                          "agente de jogada. " + ATRIBUICAO)
app.state.servico = ServicoPublico(lambda: app.state.limites,
                                   cache=RespostaCache(Path(os.getenv("CACHE_PATH", "/tmp/respostas_cache.sqlite"))))
app.state.limites = Limitador()
app.state.pronto = False


def _ip(request: Request) -> str:
    # Atrás do proxy do Cloud Run, o IP do cliente vem no 1º item do X-Forwarded-For.
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "?")


def _rid(request: Request) -> str:
    return request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]


def _erro(rid: str, http: int, codigo: str, msg: str, retry: bool = False) -> JSONResponse:
    return JSONResponse(Erro(request_id=rid, codigo=codigo, mensagem=msg, tentar_novamente=retry).model_dump(),
                        status_code=http, headers={"X-Request-ID": rid})


async def _executar(request: Request, fn):
    """Limite por pessoa, execução fora do event loop e erros no formato do contrato."""
    rid = _rid(request)
    if (msg := request.app.state.limites.pessoa(_ip(request))):
        return _erro(rid, 429, "limite_de_uso", msg, True)
    try:
        out = await run_in_threadpool(fn, rid)
    except TetoDiario as e:
        return _erro(rid, 503, "teto_diario", str(e), True)
    except QuotaExhausted:
        return _erro(rid, 503, "cota_llm_esgotada", "A cota diária do modelo acabou. Volte amanhã.", True)
    except EntradaInvalida as e:
        return _erro(rid, 422, "entrada_invalida", str(e))
    except Exception:  # noqa: BLE001
        log.exception("rid=%s erro", rid)
        return _erro(rid, 502, "falha_temporaria", "Falha ao processar. Tente de novo.", True)
    log.info("rid=%s %s status=%s lat=%.2fs", rid, request.url.path, out.get("status"), out.get("latencia_s") or 0)
    return JSONResponse(out, headers={"X-Request-ID": rid})


@app.get("/v1/saude")
def saude(request: Request):
    return {"status": "ok" if request.app.state.pronto else "aquecendo", "versao": __version__,
            "corpus": config.CORPUS, "reranker": config.RERANK_MODEL, "whisper": config.WHISPER_MODEL,
            **request.app.state.limites.estado()}


@app.post("/v1/perguntar")
async def perguntar(body: PerguntaPublica, request: Request):
    return await _executar(request, lambda rid: request.app.state.servico.perguntar(body.pergunta, "jogadores", rid))


@app.post("/v1/transcrever")
async def transcrever(request: Request, audio: UploadFile = File(...)):
    """Áudio gravado na página -> texto (Whisper large-v3-turbo em CPU). O arquivo é apagado ao fim."""
    data = await audio.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        return _erro(_rid(request), 413, "entrada_invalida", "Áudio grande demais (máx. 5 MB).")
    sufixo = Path(audio.filename or "a.webm").suffix[:8] or ".webm"

    def run(rid):
        with _uma_transcricao:
            return request.app.state.servico.transcrever(data, sufixo, rid, max_s=MAX_AUDIO_S)

    return await _executar(request, run)


@app.post("/v1/mesa")
async def mesa(request: Request, foto: UploadFile = File(...)):
    """Foto da mesa -> dados rolados (Gemini com visão). Conta 1 chamada no teto diário."""
    data = await foto.read(MAX_FOTO_BYTES + 1)
    if len(data) > MAX_FOTO_BYTES:
        return _erro(_rid(request), 413, "entrada_invalida", "Foto grande demais (máx. 8 MB).")
    sufixo = Path(foto.filename or "f.jpg").suffix[:8] or ".jpg"
    return await _executar(request, lambda rid: request.app.state.servico.ler_mesa(data, sufixo, rid))


@app.post("/v1/jogada/resolver")
async def jogada_resolver(body: ResolverIn, request: Request):
    """Agente embutido: narração (+ rolagem da foto) -> consulta as regras, faz a conta e verifica a saída."""
    return await _executar(request,
                           lambda rid: request.app.state.servico.resolver_jogada(body.texto, body.rolagem, rid))


@app.post("/v1/jogada/calcular")
def jogada_calcular(body: JogadaIn, request: Request):
    """Conta determinística da jogada (não usa LLM)."""
    return request.app.state.servico.calcular(_rid(request), body.acao, body.dados_d20, body.alvo,
                                              [a.model_dump() for a in body.bonus],
                                              [a.model_dump() for a in body.ajustes_alvo], body.modo)


@app.middleware("http")
async def limite_mcp(request: Request, call_next):
    """Cada chamada ao MCP conta no limite por pessoa, como as rotas REST."""
    if request.url.path.startswith("/mcp") and request.method == "POST":
        if (msg := request.app.state.limites.pessoa(_ip(request))):
            return _erro(_rid(request), 429, "limite_de_uso", msg, True)
    return await call_next(request)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def pagina():
    return montar_pagina(publica=True, limite_min=LIMITE_MIN, limite_dia=LIMITE_DIA, max_audio_s=MAX_AUDIO_S)


# MCP por último: o Mount("/") casa qualquer caminho, então as rotas acima precisam vir antes. Endpoint: POST /mcp
app.mount("/", _mcp_app)
