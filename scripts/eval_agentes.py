"""Avaliação de ponta a ponta do fluxo heterogêneo n8n -> Hermes -> API (data/eval/agentes_testset.jsonl).

Cada jogada entra pelo webhook do n8n, como entraria pelo celular do Mestre.

Métricas
  resultado_ok : o `resultado` final bate com o gabarito (acerto, erro, acerto_critico, indeterminado...).
  conta_ok     : `total` e `alvo_efetivo` batem (só nas jogadas em que o gabarito traz os números).
  com_fonte    : jogadas com ajuste de regra na CA/CD em que todo ajuste traz a citação.
  modo         : "agente" (Hermes resolveu) ou "degradado" (fallback só com a regra).
  latência     : mediana e p95, de ponta a ponta.
Por estrato (cobertura, natural, teste, vantagem, adversarial).

Uso:  uv run python scripts/eval_agentes.py [--url http://127.0.0.1:5678/webhook/jogada] [--ids j01,j03] [--intervalo 16]
Agente embutido (versão pública, SRD):
      uv run python scripts/eval_agentes.py --url http://127.0.0.1:8080/v1/jogada/resolver --saida agentes_eval_embutido
Cada jogada gasta chamadas do LLM do agente; com a cota grátis do Gemini, rode por partes com --ids.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
import uuid
from collections import defaultdict

import httpx

from mestre import config

TESTSET = config.DATA_DIR / "eval" / "agentes_testset.jsonl"


def p95(xs: list[float]) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, round(0.95 * (len(xs) - 1)))] if xs else 0.0


def avaliar(caso: dict, resp: dict) -> dict:
    j = resp.get("jogada") or {}
    out = {"modo": resp.get("modo"), "resultado": j.get("resultado"), "resultado_ok": j.get("resultado") == caso["esperado"]}
    if "total" in caso:
        out["conta_ok"] = j.get("total") == caso["total"] and j.get("alvo_efetivo") == caso["alvo_efetivo"]
    ajustes = j.get("ajustes_alvo") or []  # efeitos de regra; bônus declarados não têm fonte no livro
    if ajustes:
        out["com_fonte"] = all(a.get("fonte") for a in ajustes)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:5678/webhook/jogada")
    ap.add_argument("--ids", default="")
    ap.add_argument("--saida", default="agentes_eval", help="nome dos arquivos em results/")
    # O plano grátis do Flash-Lite aceita 15 requisições/min e cada jogada usa ~4: sem intervalo, a partir da
    # 4ª jogada seguida o Gemini devolve 429 e a latência medida passa a ser a da fila, não a do sistema.
    ap.add_argument("--intervalo", type=float, default=16.0, help="segundos entre jogadas (ritmo de mesa)")
    a = ap.parse_args()
    casos = [json.loads(l) for l in TESTSET.open(encoding="utf-8") if l.strip()]
    if a.ids:
        casos = [c for c in casos if c["id"] in a.ids.split(",")]
    linhas = []
    with httpx.Client(timeout=300) as cli:
        for n, c in enumerate(casos):
            if n:
                time.sleep(a.intervalo)
            rid = f"eval-{c['id']}-{uuid.uuid4().hex[:6]}"
            t0 = time.perf_counter()
            try:
                r = cli.post(a.url, json={"texto": c["texto"]}, headers={"X-Request-ID": rid, "Idempotency-Key": rid})
                resp = r.json()
                http = r.status_code
            except Exception as e:  # noqa: BLE001
                resp, http = {"erro": str(e)}, 0
            lat = time.perf_counter() - t0
            s = avaliar(c, resp) if http == 200 else {"modo": "falhou", "resultado": None, "resultado_ok": False}
            linhas.append({"id": c["id"], "estrato": c["estrato"], "http": http, "latencia_s": round(lat, 2),
                           "esperado": c["esperado"], **s, "resposta": resp})
            print(f"{c['id']} [{c['estrato']}] http={http} modo={s['modo']} esperado={c['esperado']} "
                  f"obtido={s['resultado']} {'OK' if s['resultado_ok'] else 'ERRO'} {lat:.1f}s")

    def agg(rs):
        lat = [x["latencia_s"] for x in rs]
        conta = [x["conta_ok"] for x in rs if "conta_ok" in x]
        fonte = [x["com_fonte"] for x in rs if "com_fonte" in x]
        return {"n": len(rs), "resultado_ok": round(sum(x["resultado_ok"] for x in rs) / len(rs), 3),
                "conta_ok": round(sum(conta) / len(conta), 3) if conta else None,
                "com_fonte": round(sum(fonte) / len(fonte), 3) if fonte else None,
                "modo_agente": sum(x["modo"] in ("agente", "agente_embutido") for x in rs),
                "lat_mediana_s": round(statistics.median(lat), 2), "lat_p95_s": round(p95(lat), 2)}

    por = defaultdict(list)
    for x in linhas:
        por[x["estrato"]].append(x)
    resumo = {"geral": agg(linhas), **{k: agg(v) for k, v in sorted(por.items())}}
    config.RESULTS_DIR.mkdir(exist_ok=True)
    (config.RESULTS_DIR / f"{a.saida}.json").write_text(
        json.dumps({"resumo": resumo, "jogadas": linhas}, ensure_ascii=False, indent=2), encoding="utf-8")
    md = ["| Estrato | n | resultado certo | conta certa | ajuste com fonte | modo agente | mediana | p95 |",
          "|---|---|---|---|---|---|---|---|"]
    fmt = lambda v: "-" if v is None else f"{v:.0%}"  # noqa: E731
    for k, v in resumo.items():
        md.append(f"| {k} | {v['n']} | {fmt(v['resultado_ok'])} | {fmt(v['conta_ok'])} | {fmt(v['com_fonte'])} | "
                  f"{v['modo_agente']} | {v['lat_mediana_s']} s | {v['lat_p95_s']} s |")
    (config.RESULTS_DIR / f"{a.saida}.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
