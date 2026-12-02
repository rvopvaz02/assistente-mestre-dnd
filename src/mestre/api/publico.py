"""Versão pública do assistente (v1.0): regras do SRD 5.2.1 (CC-BY-4.0) com citação e abstenção.

Rodar local:  MESTRE_CORPUS=srd uv run uvicorn mestre.api.publico:app --port 8080
Em produção:  Dockerfile na raiz (Google Cloud Run).

O que fica de fora de propósito (e por quê):
- O Livro do Jogador: material protegido. A versão pública usa só o SRD 5.2.1, sob CC-BY-4.0.
- MCP, transcrição de voz, foto da mesa e rastro: o agente (n8n + Hermes) roda local; voz e visão exigem GPU
  e mandariam áudio/fotos de terceiros para o servidor. Aqui ficam só a pergunta de regra e a conta da jogada.
- Perfil "mestre": a versão pública responde sempre como "jogadores".

Proteções de uma URL aberta (a chave do Gemini é do autor):
- Por pessoa (IP): no máximo LIMITE_MIN perguntas por minuto e LIMITE_DIA por dia.
- Global: no máximo TETO_LLM_DIA chamadas ao LLM por dia. Respostas do cache não contam.
- Pergunta com até 300 caracteres. No Cloud Run, uma instância só (os contadores ficam em memória).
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

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from mestre import __version__, config
from mestre.api.contrato import Erro, JogadaIn
from mestre.api.servico import RespostaCache, Servico

log = logging.getLogger("mestre.publico")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

LIMITE_MIN = int(os.getenv("LIMITE_MIN", "10"))
LIMITE_DIA = int(os.getenv("LIMITE_DIA", "60"))
TETO_LLM_DIA = int(os.getenv("TETO_LLM_DIA", "300"))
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
                return f"Limite de {LIMITE_MIN} perguntas por minuto. Espere um pouco."
            if self._dia[ip] >= LIMITE_DIA:
                return f"Limite de {LIMITE_DIA} perguntas por dia nesta demonstração."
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


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Aquecimento SÍNCRONO, antes de aceitar requisições. No Cloud Run com cobrança por requisição, a CPU fica
    # limitada fora das requisições: um aquecimento em segundo plano quase não anda (ficou 4 min "aquecendo")
    # e ainda disputou com a 1ª pergunta. Durante a subida o contêiner tem CPU cheia, e o servidor só passa a
    # escutar a porta quando o índice está pronto.
    if os.getenv("MESTRE_AQUECER", "1") == "1":
        t0 = time.perf_counter()
        await run_in_threadpool(lambda: _app.state.servico.comp.assistant.index.search("aquecimento", k=1))
        log.info("índice do SRD pronto em %.1fs", time.perf_counter() - t0)
    _app.state.pronto = True
    yield


app = FastAPI(title="Assistente de Mestre D&D — demo pública", version=__version__, lifespan=lifespan,
              description="Regras do SRD 5.2.1 (CC-BY-4.0) com citação e abstenção. " + ATRIBUICAO)
app.state.servico = Servico(cache=RespostaCache(Path(os.getenv("CACHE_PATH", "/tmp/respostas_cache.sqlite"))))
app.state.limites = Limitador()
app.state.pronto = False


def _ip(request: Request) -> str:
    # Atrás do proxy do Cloud Run, o IP do cliente vem no 1º item do X-Forwarded-For.
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "?")


def _erro(rid: str, http: int, codigo: str, msg: str, retry: bool = False) -> JSONResponse:
    return JSONResponse(Erro(request_id=rid, codigo=codigo, mensagem=msg, tentar_novamente=retry).model_dump(),
                        status_code=http, headers={"X-Request-ID": rid})


@app.get("/v1/saude")
def saude(request: Request):
    return {"status": "ok" if request.app.state.pronto else "aquecendo", "versao": __version__,
            "corpus": config.CORPUS, "reranker": config.RERANK_MODEL, **request.app.state.limites.estado()}


@app.post("/v1/perguntar")
async def perguntar(body: PerguntaPublica, request: Request):
    rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
    lim: Limitador = request.app.state.limites
    if (msg := lim.pessoa(_ip(request))):
        return _erro(rid, 429, "limite_de_uso", msg, True)
    serv: Servico = request.app.state.servico
    from mestre.api.servico import impressao_digital

    em_cache = serv.cache.get(RespostaCache.chave(body.pergunta, "jogadores", impressao_digital())) is not None
    if not em_cache and not lim.reservar_llm():
        return _erro(rid, 503, "teto_diario", "A demonstração atingiu o limite diário de uso. Volte amanhã.", True)
    try:
        out = await run_in_threadpool(serv.perguntar, body.pergunta, "jogadores", rid)
    except Exception as e:  # noqa: BLE001
        from mestre.llm import QuotaExhausted

        if isinstance(e, QuotaExhausted):
            return _erro(rid, 503, "cota_llm_esgotada", "A cota diária do modelo acabou. Volte amanhã.", True)
        log.exception("rid=%s erro", rid)
        return _erro(rid, 502, "falha_temporaria", "Falha ao consultar o modelo. Tente de novo.", True)
    log.info("rid=%s status=%s cache=%s lat=%.2fs", rid, out["status"], out.get("cache"), out["latencia_s"])
    return JSONResponse(out, headers={"X-Request-ID": rid})


@app.post("/v1/jogada/calcular")
def jogada_calcular(body: JogadaIn, request: Request):
    """Conta determinística da jogada (não usa LLM)."""
    rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
    return request.app.state.servico.calcular(rid, body.acao, body.dados_d20, body.alvo,
                                              [a.model_dump() for a in body.bonus],
                                              [a.model_dump() for a in body.ajustes_alvo], body.modo)


@app.get("/", response_class=HTMLResponse)
def pagina():
    return PAGINA


PAGINA = """<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Assistente de Mestre — demo</title>
<style>
:root { --fundo:#f6f7f9; --cartao:#fff; --texto:#1f2328; --suave:#59636e; --borda:#d1d9e0; --acento:#7a2e1f; }
@media (prefers-color-scheme: dark) { :root { --fundo:#0f1115; --cartao:#171a20; --texto:#e6e8eb;
  --suave:#9aa4ae; --borda:#2c323b; --acento:#e0895f; } }
* { box-sizing:border-box } body { margin:0; background:var(--fundo); color:var(--texto);
  font:16px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width:760px; margin:0 auto; padding:28px 16px 48px; }
h1 { font-size:1.5rem; margin:0 0 4px } .sub { color:var(--suave); margin:0 0 20px }
.cartao { background:var(--cartao); border:1px solid var(--borda); border-radius:10px; padding:16px; margin:14px 0 }
textarea { width:100%; min-height:84px; padding:10px; border-radius:8px; border:1px solid var(--borda);
  background:var(--fundo); color:var(--texto); font:inherit; resize:vertical }
button { margin-top:10px; padding:9px 18px; border:0; border-radius:8px; background:var(--acento); color:#fff;
  font:inherit; font-weight:600; cursor:pointer } button:disabled { opacity:.6; cursor:wait }
.ex { display:flex; flex-wrap:wrap; gap:6px; margin-top:10px } .ex span { font-size:.85rem; padding:3px 9px;
  border:1px solid var(--borda); border-radius:999px; cursor:pointer; color:var(--suave) }
.resp { white-space:pre-wrap } .fontes { color:var(--suave); font-size:.9rem; margin-top:10px }
.meta { color:var(--suave); font-size:.8rem; margin-top:8px } .abst { border-left:4px solid var(--acento) }
footer { color:var(--suave); font-size:.8rem; margin-top:28px } a { color:var(--acento) }
</style></head><body><main>
<h1>Assistente de Mestre</h1>
<p class="sub">Pergunte uma regra de D&amp;D em português. A resposta vem do <b>SRD 5.2.1</b> (em inglês),
com a página citada; se a regra não estiver no material, o assistente prefere não responder.</p>
<div class="cartao">
  <textarea id="q" maxlength="300" placeholder="Ex.: Quanto a meia-cobertura soma na CA?"></textarea>
  <button id="b">Perguntar</button>
  <div class="ex" id="ex"></div>
</div>
<div id="out"></div>
<footer>
  Demonstração do TCC "Assistente de Mestre" (BI Master, PUC-Rio). Código e avaliação:
  <a href="https://github.com/rvopvaz02/assistente-mestre-dnd">github.com/rvopvaz02/assistente-mestre-dnd</a>.
  Limites: 10 perguntas por minuto e 60 por dia. As perguntas são enviadas ao Gemini (Google).<br><br>
  This work includes material from the System Reference Document 5.2.1 ("SRD 5.2.1") by Wizards of the Coast
  LLC, available at <a href="https://www.dndbeyond.com/srd">https://www.dndbeyond.com/srd</a>. The SRD 5.2.1 is
  licensed under the Creative Commons Attribution 4.0 International License, available at
  <a href="https://creativecommons.org/licenses/by/4.0/legalcode">https://creativecommons.org/licenses/by/4.0/legalcode</a>.
</footer>
</main>
<script>
const ex = ["Quanto a meia-cobertura soma na CA?", "Estou caído: ataques contra mim têm vantagem?",
            "Quanto dano causa uma queda?", "O que a ação Esquivar faz?", "Quanto dano causa a Bola de Fogo?"];
const q = document.getElementById("q"), b = document.getElementById("b"), out = document.getElementById("out");
for (const e of ex) { const s = document.createElement("span"); s.textContent = e;
  s.onclick = () => { q.value = e; perguntar(); }; document.getElementById("ex").appendChild(s); }
function el(tag, cls, txt) { const x = document.createElement(tag); if (cls) x.className = cls;
  if (txt !== undefined) x.textContent = txt; return x; }
async function perguntar() {
  const pergunta = q.value.trim(); if (pergunta.length < 3) return;
  b.disabled = true; b.textContent = "Consultando...";
  const card = el("div", "cartao"); out.prepend(card);
  card.appendChild(el("div", "meta", pergunta));
  try {
    const r = await fetch("/v1/perguntar", { method: "POST", headers: { "Content-Type": "application/json" },
                                             body: JSON.stringify({ pergunta }) });
    const d = await r.json();
    if (!r.ok) { card.appendChild(el("div", "resp", d.mensagem || "Erro.")); return; }
    if (d.status === "abstencao") card.classList.add("abst");
    card.appendChild(el("div", "resp", d.resposta));
    if (d.fontes && d.fontes.length) {
      const f = el("div", "fontes"); f.appendChild(el("b", "", "Fontes: "));
      f.appendChild(document.createTextNode(d.fontes.map(x => "[" + x.ref + "] " + x.citacao).join("  ·  ")));
      card.appendChild(f);
    }
    card.appendChild(el("div", "meta", (d.cache ? "do cache · " : "") + d.latencia_s + " s"));
  } catch (e) { card.appendChild(el("div", "resp", "Falha de rede. Tente de novo.")); }
  finally { b.disabled = false; b.textContent = "Perguntar"; }
}
b.onclick = perguntar;
q.addEventListener("keydown", e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) perguntar(); });
</script></body></html>"""
