"""Porta MCP da API (/mcp): as ferramentas que o agente Hermes usa.

Por que MCP e não um script de terminal: o agente recebe só estas duas ferramentas, com schema de
entrada validado, e o terminal dele pode ficar desligado. Uma narração maliciosa ("rode rm -rf...")
não tem como virar comando no computador; no máximo vira uma pergunta de regra.

Decisões de segurança
- O perfil é sempre "jogadores": o agente nunca enxerga as notas secretas do Mestre.
- Erros voltam como resultado estruturado (status "erro"), não como exceção, para o agente poder
  registrar a falha e marcar a jogada como indeterminada em vez de inventar.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Callable, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from mestre.api.contrato import AjusteIn

log = logging.getLogger("mestre.mcp")


def erro_estruturado(rid: str, e: Exception) -> dict:
    from mestre.llm import QuotaExhausted

    if isinstance(e, QuotaExhausted):
        return {"request_id": rid, "status": "erro", "codigo": "cota_llm_esgotada", "tentar_novamente": False,
                "mensagem": "Cota diária do LLM esgotada: marque a jogada como indeterminada."}
    log.exception("rid=%s erro na ferramenta MCP", rid)
    return {"request_id": rid, "status": "erro", "codigo": "falha_consulta", "tentar_novamente": True,
            "mensagem": f"{type(e).__name__}: {e}"[:300]}


def criar_mcp(get_servico: Callable) -> MCPServer:
    mcp = MCPServer("assistente-mestre-dnd")

    @mcp.tool(title="Consultar regra de D&D 5e",
              annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    def consultar_regra(pergunta: str, request_id: str = "") -> dict[str, Any]:
        """Consulta UMA regra de D&D 5e no material indexado (RAG com citação e abstenção): o Livro do
        Jogador na versão local, o SRD 5.2.1 na versão pública.

        Faça uma pergunta curta e objetiva por condição, ex.: "Quanto a meia-cobertura soma na CA?".
        Retorna status "ok" (resposta + fontes), "abstencao" (a regra não está no material: não aplique
        nada) ou "erro". Repasse o request_id da jogada.
        """
        rid = request_id or uuid.uuid4().hex[:16]
        pergunta = (pergunta or "").strip()[:1000]
        if len(pergunta) < 3:
            return {"request_id": rid, "status": "erro", "codigo": "entrada_invalida",
                    "mensagem": "pergunta vazia", "tentar_novamente": False}
        try:
            out = get_servico().perguntar(pergunta, "jogadores", rid)
        except Exception as e:  # noqa: BLE001
            return erro_estruturado(rid, e)
        log.info("rid=%s mcp consultar_regra status=%s cache=%s", rid, out["status"], out.get("cache"))
        return out

    @mcp.tool(title="Calcular resultado da jogada",
              annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False, idempotent_hint=True))
    def calcular_jogada(acao: Literal["ataque", "teste_habilidade", "teste_resistencia"], dados_d20: list[int],
                        alvo: int, bonus: list[AjusteIn] | None = None, ajustes_alvo: list[AjusteIn] | None = None,
                        modo: Literal["normal", "vantagem", "desvantagem"] = "normal", request_id: str = "") -> dict[str, Any]:
        """Faz a conta da jogada de forma determinística. NUNCA some ou compare de cabeça: use esta ferramenta.

        dados_d20: valor(es) do d20 (2 valores com vantagem/desvantagem). alvo: CA (ataque) ou CD (testes)
        informada. bonus: somados à rolagem. ajustes_alvo: somados à CA/CD, cada um com a `fonte` (citação)
        que veio de consultar_regra. Trata 20 e 1 naturais em ataques.
        """
        rid = request_id or uuid.uuid4().hex[:16]
        out = get_servico().calcular(rid, acao, dados_d20, alvo, [a.model_dump() for a in bonus or []],
                                     [a.model_dump() for a in ajustes_alvo or []], modo)
        log.info("rid=%s mcp calcular_jogada resultado=%s", rid, out["resultado"])
        return out

    return mcp
