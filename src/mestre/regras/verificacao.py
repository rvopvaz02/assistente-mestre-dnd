"""Rastro por request_id e verificação determinística da saída do agente.

Falha encontrada no teste de falhas: com a API fora do ar, o agente devolveu `resultado: indeterminado`
(correto), mas preencheu total, CA efetiva e um ajuste com a citação "Cobertura, p. 198" de memória.
Nada disso tinha vindo do sistema. O LLM "lembra" a forma da resposta mesmo quando a ferramenta falha.

Correção: a API registra o que ela mesma devolveu em cada jogada (fontes de consultar_regra e o resultado
de calcular_jogada). Antes de responder ao Mestre, o n8n manda a saída do agente para
`verificar_jogada`, que só deixa passar o que confere com esse rastro:
- fonte citada que a API não devolveu nesta jogada -> o ajuste sai e a condição vai para `nao_resolvido`;
- total, CA/CD efetiva e resultado vêm do último cálculo real; divergência é corrigida e registrada;
- resultado diferente de `indeterminado` sem nenhum cálculo real -> vira `indeterminado`.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict


class Rastro:
    """Memória curta (em processo) do que a API respondeu por request_id. Limitada em tamanho e tempo."""

    def __init__(self, max_ids: int = 2000, ttl_s: int = 3600):
        self._d: OrderedDict[str, dict] = OrderedDict()
        self._lock = threading.Lock()
        self.max_ids, self.ttl_s = max_ids, ttl_s

    def _get(self, rid: str) -> dict:
        r = self._d.get(rid)
        if r is None or time.time() - r["criado"] > self.ttl_s:
            r = {"criado": time.time(), "consultas": [], "calculos": [], "hermes_sessao": ""}
            self._d[rid] = r
        self._d.move_to_end(rid)
        while len(self._d) > self.max_ids:
            self._d.popitem(last=False)
        return r

    def consulta(self, rid: str, pergunta: str, out: dict) -> None:
        with self._lock:
            self._get(rid)["consultas"].append({"pergunta": pergunta, "status": out.get("status"),
                                                "fontes": [f["citacao"] for f in out.get("fontes") or []],
                                                "cache": bool(out.get("cache"))})

    def sessao(self, rid: str, hermes_sessao: str) -> None:
        """Liga o request_id à sessão do Hermes: o Hermes não grava o nosso id no log dele."""
        if hermes_sessao:
            with self._lock:
                self._get(rid)["hermes_sessao"] = hermes_sessao

    def calculo(self, rid: str, resultado: dict) -> None:
        with self._lock:
            self._get(rid)["calculos"].append({k: resultado.get(k) for k in
                                               ("resultado", "total", "alvo_efetivo", "d20_usado", "fontes")})

    def ver(self, rid: str) -> dict:
        with self._lock:
            r = self._d.get(rid)
            if r is None or time.time() - r["criado"] > self.ttl_s:
                return {"request_id": rid, "consultas": [], "calculos": [], "hermes_sessao": ""}
            return {"request_id": rid, "consultas": list(r["consultas"]), "calculos": list(r["calculos"]),
                    "hermes_sessao": r.get("hermes_sessao", "")}


def verificar_jogada(jogada: dict, rastro: dict) -> dict:
    """Devolve {"jogada": saída corrigida, "verificacao": {"confere": bool, "divergencias": [...]}}."""
    j = dict(jogada or {})
    div: list[str] = []
    fontes_ok = {f for c in rastro.get("consultas", []) for f in c["fontes"]}
    fontes_ok |= {f for c in rastro.get("calculos", []) for f in c.get("fontes") or []}

    ajustes, nao_res = [], list(j.get("nao_resolvido") or [])
    for a in j.get("ajustes_alvo") or []:
        if a.get("fonte") and a["fonte"] in fontes_ok:
            ajustes.append(a)
        else:
            div.append(f"ajuste '{a.get('origem')}' cita fonte que a API não devolveu nesta jogada")
            nao_res.append(a.get("origem", "?"))
    j["ajustes_alvo"], j["nao_resolvido"] = ajustes, nao_res

    calc = (rastro.get("calculos") or [None])[-1]
    if calc is None:
        if j.get("resultado") not in (None, "indeterminado"):
            div.append(f"resultado '{j.get('resultado')}' sem cálculo real na API")
        if j.get("total") is not None or j.get("alvo_efetivo") is not None:
            div.append("total/CA efetiva sem cálculo real: removidos")
        j.update(resultado="indeterminado", total=None, alvo_efetivo=None)
    else:
        for campo in ("resultado", "total", "alvo_efetivo"):
            if j.get(campo) != calc.get(campo):
                div.append(f"{campo}: agente disse {j.get(campo)!r}, cálculo real {calc.get(campo)!r}")
                j[campo] = calc.get(campo)
    erros = list(j.get("erros") or [])
    if div:
        erros.append("saída do agente corrigida pela verificação do rastro")
    j["erros"] = erros
    return {"jogada": j, "verificacao": {"confere": not div, "divergencias": div,
                                         "consultas": len(rastro.get("consultas", [])),
                                         "calculos": len(rastro.get("calculos", []))}}
