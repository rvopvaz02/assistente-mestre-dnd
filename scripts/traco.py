"""Traço de uma jogada do início ao fim, a partir do request_id (X-Request-ID).

Junta três fontes que se ligam pelo request_id:
  1. Rastro da API (GET /v1/rastro/{id}): consultas de regra, cálculos e o id da sessão do Hermes.
  2. Log da API (agentes/.ferramentas/logs/api.log): cada chamada de ferramenta e de rota com esse id.
  3. Log do Hermes (%LOCALAPPDATA%/hermes/logs/agent.log): cada chamada ao LLM e cada ferramenta da sessão.
     O Hermes não grava o nosso id; a ligação vem do X-Hermes-Session-Id que o n8n repassa à API.

Uso:  uv run python scripts/traco.py <request_id> [--api http://127.0.0.1:8000]
Saída: a linha do tempo em Markdown (stdout), com latência, tokens e custo estimado da jogada.
"""

from __future__ import annotations

import argparse
import os
import re
from datetime import datetime
from pathlib import Path

import httpx

RAIZ = Path(__file__).resolve().parents[1]
LOG_API = RAIZ / "agentes" / ".ferramentas" / "logs" / "api.log"
LOG_HERMES = Path(os.getenv("HERMES_HOME") or Path(os.environ.get("LOCALAPPDATA", "")) / "hermes") / "logs" / "agent.log"
# Preço pago do gemini-3.5-flash-lite (US$ por token). O projeto roda no plano grátis; isto é o custo se fosse pago.
PRECO_IN, PRECO_OUT = 0.30 / 1e6, 2.50 / 1e6
TS = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3})")


def _ts(linha: str) -> datetime | None:
    m = TS.match(linha)
    return datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S,%f") if m else None


def eventos_api(rid: str) -> list[tuple[datetime, str, str]]:
    out = []
    if LOG_API.exists():
        for l in LOG_API.read_text(encoding="utf-8", errors="replace").splitlines():
            if f"rid={rid} " in l and (t := _ts(l)):
                out.append((t, "API", l.split(f"rid={rid} ", 1)[1].strip()))
    return out


def eventos_hermes(sessao: str) -> tuple[list[tuple[datetime, str, str]], dict]:
    out, tot = [], {"chamadas_llm": 0, "tokens_in": 0, "tokens_out": 0, "tokens_cache": 0}
    if not sessao or not LOG_HERMES.exists():
        return out, tot
    for l in LOG_HERMES.read_text(encoding="utf-8", errors="replace").splitlines():
        if f"[{sessao}]" not in l or not (t := _ts(l)):
            continue
        if "API call #" in l:
            m = re.search(r"API call #(\d+): model=(\S+).*?in=(\d+) out=(\d+).*?latency=([\d.]+)s(?:.*?cache=(\d+)/)?", l)
            if m:
                n, modelo, i, o, lat, cache = m.groups()
                tot["chamadas_llm"] += 1
                tot["tokens_in"] += int(i)
                tot["tokens_out"] += int(o)
                tot["tokens_cache"] += int(cache or 0)
                out.append((t, "Hermes", f"LLM #{n} ({modelo}): {i} tokens de entrada, {o} de saída, {lat} s"))
        elif "tool " in l and "completed" in l:
            m = re.search(r"tool (\S+) completed \(([\d.]+)s", l)
            if m:
                out.append((t, "Hermes", f"ferramenta {m.group(1)} ({m.group(2)} s)"))
        elif "conversation turn" in l:
            out.append((t, "Hermes", "início da sessão (recebeu a narração do n8n)"))
    return out, tot


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("request_id")
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    a = ap.parse_args()
    try:
        rastro = httpx.get(f"{a.api}/v1/rastro/{a.request_id}", timeout=5).json()
    except Exception as e:  # noqa: BLE001
        rastro = {"consultas": [], "calculos": [], "hermes_sessao": "", "erro": str(e)}
    sessao = rastro.get("hermes_sessao", "")
    ev_h, tot = eventos_hermes(sessao)
    eventos = sorted(eventos_api(a.request_id) + ev_h)
    if not eventos:
        raise SystemExit(f"Nada encontrado para {a.request_id}: a API precisa estar no ar (o rastro fica em memória).")
    t0 = eventos[0][0]
    print(f"# Traço da jogada `{a.request_id}`\n")
    print(f"Sessão do Hermes: `{sessao or 'desconhecida'}`\n")
    print("| +s | Processo | Evento |\n|---|---|---|")
    for t, proc, txt in eventos:
        print(f"| {(t - t0).total_seconds():.2f} | {proc} | {txt} |")
    dur = (eventos[-1][0] - t0).total_seconds()
    custo = tot["tokens_in"] * PRECO_IN + tot["tokens_out"] * PRECO_OUT
    print(f"\n**Resumo:** {dur:.1f} s do 1º ao último evento registrado; {tot['chamadas_llm']} chamadas ao LLM do agente; "
          f"{tot['tokens_in']} tokens de entrada ({tot['tokens_cache']} vindos do cache do provedor) e "
          f"{tot['tokens_out']} de saída; custo estimado US$ {custo:.4f} no plano pago do Flash-Lite.")
    for c in rastro.get("consultas", []):
        print(f"\n- Consulta de regra: \"{c['pergunta']}\" -> {c['status']}{' (cache)' if c.get('cache') else ''}; "
              f"fontes: {', '.join(c['fontes']) or 'nenhuma'}")
    for c in rastro.get("calculos", []):
        print(f"- Cálculo: total {c.get('total')} contra {c.get('alvo_efetivo')} -> {c.get('resultado')}")


if __name__ == "__main__":
    main()
