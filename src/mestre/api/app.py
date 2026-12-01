"""API FastAPI do assistente (processo 3 do fluxo n8n -> Hermes -> API).

Rodar:  uv run uvicorn mestre.api.app:app --host 127.0.0.1 --port 8000
Portas: REST em /v1 (n8n, scripts) e MCP em /mcp (agente Hermes). As duas usam o mesmo Servico.
Docs interativas do contrato: http://localhost:8000/docs
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from mestre import __version__, config
from mestre.api.contrato import Dado, Erro, JogadaIn, VerificarIn, MesaOut, PerguntaIn, PerguntaOut, Saude, TranscricaoOut
from mestre.api.idempotencia import IdempotencyStore
from mestre.api.mcp_server import criar_mcp
from mestre.api.servico import Servico
from mcp.server.transport_security import TransportSecuritySettings

log = logging.getLogger("mestre.api")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

mcp = criar_mcp(lambda: app.state.servico)
# Proteção contra DNS rebinding: só aceita Host local. Quem roda o agente em contêiner acrescenta o
# host dele em MESTRE_MCP_HOSTS (ex.: "host.docker.internal:*"), sem desligar a proteção.
_hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"] + [h.strip() for h in os.getenv("MESTRE_MCP_HOSTS", "").split(",")
                                                       if h.strip()]
# json_response: cada chamada volta como um JSON só (sem stream), mais simples de depurar e de testar.
mcp_app = mcp.streamable_http_app(json_response=True, stateless_http=True,
                                  transport_security=TransportSecuritySettings(allowed_hosts=_hosts))


def _aquecer(_app: FastAPI) -> None:
    t0 = time.perf_counter()
    _app.state.servico.comp.assistant.index.search("aquecimento", k=1)
    _app.state.aquecido = True
    log.info("RAG aquecido em %.1fs", time.perf_counter() - t0)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Aquecimento opcional: índice + embeddings + reranker (carregado só na 1ª busca) levam ~30 s. Em segundo
    # plano, a API já responde /v1/saude enquanto isso, e a primeira jogada da sessão não paga a espera.
    if os.getenv("MESTRE_AQUECER") == "1":
        threading.Thread(target=_aquecer, args=(_app,), name="aquecer-rag", daemon=True).start()
    # O app MCP montado não roda o próprio lifespan; quem abre o gerenciador de sessões é a API.
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Assistente de Mestre D&D", version=__version__,
              description="Contrato v1. Ver src/mestre/api/contrato.py para as regras.", lifespan=lifespan)
app.state.servico = Servico()
app.state.comp = app.state.servico.comp
app.state.idem = IdempotencyStore(config.DATA_DIR / "processed" / "idempotencia.sqlite")


# ---------- infraestrutura: correlação, autenticação, erros ----------

@app.middleware("http")
async def correlation(request: Request, call_next):
    rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
    request.state.rid = rid
    key = os.getenv("MESTRE_API_KEY")
    protegido = request.url.path.startswith(("/v1/", "/mcp")) and request.url.path != "/v1/saude"
    if key and protegido:
        if request.headers.get("Authorization") != f"Bearer {key}":
            return JSONResponse(Erro(request_id=rid, codigo="nao_autorizado", mensagem="Bearer token inválido").model_dump(),
                                status_code=401, headers={"X-Request-ID": rid})
    t0 = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = rid
    log.info("rid=%s %s %s -> %s em %.2fs", rid, request.method, request.url.path, response.status_code,
             time.perf_counter() - t0)
    return response


def _error(rid: str, http: int, codigo: str, msg: str, retry: bool) -> JSONResponse:
    headers = {"X-Request-ID": rid}
    if retry:
        headers["Retry-After"] = "30"
    return JSONResponse(Erro(request_id=rid, codigo=codigo, mensagem=msg, tentar_novamente=retry).model_dump(),
                        status_code=http, headers=headers)


def _classify(rid: str, e: Exception) -> JSONResponse:
    from mestre.llm import QuotaExhausted

    if isinstance(e, QuotaExhausted):
        return _error(rid, 503, "cota_llm_esgotada", "Cota diária do LLM esgotada.", True)
    name = type(e).__name__
    if "APIError" in name or "ServerError" in name or "ClientError" in name:
        return _error(rid, 502, "llm_indisponivel", f"Falha no provedor de LLM: {e}"[:300], True)
    log.exception("rid=%s erro interno", rid)
    return _error(rid, 500, "erro_interno", f"{name}: {e}"[:300], False)


_travas: dict[str, asyncio.Lock] = {}


async def _idempotent(request: Request, body_hash: str, handler):
    """Executa `handler()` uma vez por Idempotency-Key; repetições devolvem a resposta gravada.

    A trava por chave cobre a repetição que chega enquanto a primeira ainda está rodando (ex.: o cliente
    desistiu por timeout e tentou de novo): a segunda espera e recebe a resposta gravada, sem gastar cota.
    """
    rid = request.state.rid
    key = request.headers.get("Idempotency-Key")
    if not key:
        return await _executar(rid, handler)
    store: IdempotencyStore = request.app.state.idem
    trava = _travas.setdefault(key, asyncio.Lock())
    async with trava:
        hit = store.get(key, request.url.path, body_hash)
        if hit and hit[0] == "conflito":
            return _error(rid, 409, "idempotencia_conflito", "Idempotency-Key já usada com outro corpo.", False)
        if hit:
            return JSONResponse(hit[2], status_code=hit[1], headers={"Idempotent-Replay": "true", "X-Request-ID": rid})
        resp = await _executar(rid, handler)
        if resp.status_code == 200:  # erros não são gravados: a repetição deve tentar de novo
            store.put(key, request.url.path, body_hash, 200, json.loads(resp.body))
    if not trava.locked():
        _travas.pop(key, None)
    return resp


async def _executar(rid: str, handler) -> JSONResponse:
    try:
        # handler é síncrono e pode levar segundos (LLM, Whisper): roda fora do event loop para não
        # travar as outras requisições (ex.: /v1/saude e o fallback do n8n chegando ao mesmo tempo).
        data = await run_in_threadpool(handler)
    except Exception as e:  # noqa: BLE001
        return _classify(rid, e)
    return JSONResponse(data, status_code=200)


# ---------- rotas ----------

@app.get("/v1/saude", response_model=Saude)
def saude(request: Request):
    comp = request.app.state.comp
    comps = {
        "indice_rag": "ok" if config.CHUNKS_PATH.exists() else "ausente",
        "llm": "ok" if os.getenv("GEMINI_API_KEY") else "sem_chave",
        "rag": "carregado" if getattr(request.app.state, "aquecido", False) else "sob_demanda",
        "whisper": "carregado" if "transcriber" in comp.__dict__ else "sob_demanda",
    }
    ok = comps["indice_rag"] == "ok" and comps["llm"] == "ok"
    return Saude(status="ok" if ok else "degradado", versao=__version__, componentes=comps)


@app.post("/v1/perguntar", response_model=PerguntaOut, responses={409: {"model": Erro}, 502: {"model": Erro}, 503: {"model": Erro}})
async def perguntar(body: PerguntaIn, request: Request):
    raw = await request.body()

    def run() -> dict:
        return request.app.state.servico.perguntar(body.pergunta, body.perfil, request.state.rid)

    return await _idempotent(request, IdempotencyStore.body_hash(raw), run)


@app.post("/v1/jogada/calcular")
def jogada_calcular(body: JogadaIn, request: Request):
    """Conta determinística da jogada (a mesma da ferramenta MCP calcular_jogada)."""
    return request.app.state.servico.calcular(request.state.rid, body.acao, body.dados_d20, body.alvo,
                                              [a.model_dump() for a in body.bonus],
                                              [a.model_dump() for a in body.ajustes_alvo], body.modo)


@app.get("/v1/rastro/{rid}")
def rastro(rid: str, request: Request):
    """Tudo o que a API devolveu numa jogada (consultas de regra e cálculos): o traço da tarefa."""
    return request.app.state.servico.rastro.ver(rid)


@app.post("/v1/jogada/verificar")
def jogada_verificar(body: VerificarIn, request: Request):
    """Confere a saída do agente contra o rastro da jogada; o n8n chama antes de responder ao Mestre."""
    from mestre.regras.verificacao import verificar_jogada

    rastro = request.app.state.servico.rastro
    rastro.sessao(body.request_id, body.hermes_sessao)
    return verificar_jogada(body.jogada, rastro.ver(body.request_id))


def _save_upload(data: bytes, suffix: str) -> Path:
    f = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    f.write(data)
    f.close()
    return Path(f.name)


@app.post("/v1/transcrever", response_model=TranscricaoOut)
async def transcrever(request: Request, audio: UploadFile = File(...)):
    data = await audio.read()

    def run() -> dict:
        from mestre.asr.vocab import build_prompt, load_terms

        path = _save_upload(data, Path(audio.filename or "a.wav").suffix or ".wav")
        try:
            t = request.app.state.comp.transcriber.transcribe(path, prompt=build_prompt(load_terms(config.VOCAB_TERMS)))
        finally:
            path.unlink(missing_ok=True)
        return TranscricaoOut(request_id=request.state.rid, status="ok", texto=t.text,
                              duracao_audio_s=round(t.seconds_audio, 2), latencia_s=round(t.seconds_processing, 3),
                              dispositivo=t.device).model_dump()

    return await _idempotent(request, IdempotencyStore.body_hash(data), run)


@app.post("/v1/mesa", response_model=MesaOut)
async def mesa(request: Request, foto: UploadFile = File(...), contexto: str = Form("")):
    data = await foto.read()

    def run() -> dict:
        from mestre.vision.table import read_table

        path = _save_upload(data, Path(foto.filename or "f.jpg").suffix or ".jpg")
        try:
            r = read_table(path, request.app.state.comp.vision_llm)
        finally:
            path.unlink(missing_ok=True)
        dados = [Dado(**{k: d.get(k) for k in ("tipo", "valor", "cor", "confianca")}) for d in r.leitura.get("dados") or []]
        return MesaOut(request_id=request.state.rid, status="ok", dados=dados,
                       soma=sum(d.valor or 0 for d in dados), miniaturas=r.leitura.get("miniaturas") or [],
                       mapa=r.leitura.get("mapa") or {}, observacoes=r.leitura.get("observacoes") or "",
                       latencia_s=round(r.latencia_s, 3)).model_dump()

    return await _idempotent(request, IdempotencyStore.body_hash(data + contexto.encode()), run)


# MCP por último: o Mount("/") casa qualquer caminho, então as rotas acima precisam vir antes.
# Endpoint resultante: POST /mcp
app.mount("/", mcp_app)
