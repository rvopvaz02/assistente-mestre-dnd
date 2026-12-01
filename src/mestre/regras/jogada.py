"""Cálculo determinístico de uma jogada de D&D 5e (ataque, teste de habilidade ou de resistência).

Divisão de trabalho no fluxo de agentes:
- o agente (LLM) lê a narração, decide quais condições de regra se aplicam e consulta cada uma no RAG;
- esta função faz a conta: escolhe o d20 (vantagem/desvantagem), soma os bônus, ajusta a CA/CD e compara.

LLMs erram aritmética e esquecem casos de borda (20 e 1 naturais). Código não. Cada ajuste carrega a
fonte que o agente obteve do RAG, então o resultado continua auditável.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

Acao = Literal["ataque", "teste_habilidade", "teste_resistencia"]
Modo = Literal["normal", "vantagem", "desvantagem"]

# Regra fixa aplicada pelo código; a citação aponta para o trecho do corpus que a sustenta.
REGRA_1_OU_20 = "Livro do Jogador D&D 5e (PT-BR), Rolando 1 Ou 20, p. 196"


@dataclass
class Ajuste:
    origem: str
    valor: int
    fonte: str = ""


@dataclass
class Resultado:
    acao: str
    d20_usado: int | None
    dados_d20: list[int]
    modo: str
    total: int | None
    alvo_base: int
    alvo_efetivo: int
    resultado: Literal["acerto", "acerto_critico", "erro", "erro_automatico", "sucesso", "falha", "indeterminado"]
    explicacao: str
    passos: list[str] = field(default_factory=list)
    fontes: list[str] = field(default_factory=list)
    erros: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _ajustes(itens) -> list[Ajuste]:
    out = []
    for a in itens or []:
        a = a if isinstance(a, Ajuste) else Ajuste(**a)
        out.append(Ajuste(str(a.origem), int(a.valor), str(a.fonte or "")))
    return out


def calcular_jogada(acao: Acao, dados_d20: list[int], alvo: int, bonus=None, ajustes_alvo=None,
                    modo: Modo = "normal") -> Resultado:
    """Resolve a jogada.

    acao: "ataque" compara com a CA; testes comparam com a CD.
    dados_d20: valores dos d20 rolados (1 com rolagem normal, 2 com vantagem/desvantagem).
    alvo: CA (ataque) ou CD (testes) informada na narração, sem ajustes.
    bonus: somados à rolagem, ex. [{"origem": "proficiência + Força", "valor": 5}].
    ajustes_alvo: somados à CA/CD, ex. [{"origem": "meia-cobertura", "valor": 2, "fonte": "..."}].
    modo: "vantagem" usa o maior d20; "desvantagem", o menor.
    """
    bonus_l, ajustes_l = _ajustes(bonus), _ajustes(ajustes_alvo)
    alvo_ef = int(alvo) + sum(a.valor for a in ajustes_l)
    fontes = sorted({a.fonte for a in bonus_l + ajustes_l if a.fonte})
    nome_alvo = "CA" if acao == "ataque" else "CD"
    base = dict(acao=acao, dados_d20=list(dados_d20), modo=modo, alvo_base=int(alvo), alvo_efetivo=alvo_ef,
                fontes=fontes)

    def indeterminado(msg: str) -> Resultado:
        return Resultado(d20_usado=None, total=None, resultado="indeterminado", explicacao=msg, erros=[msg], **base)

    if acao not in ("ataque", "teste_habilidade", "teste_resistencia"):
        return indeterminado(f"ação desconhecida: {acao!r}")
    if not dados_d20 or any(not 1 <= int(d) <= 20 for d in dados_d20):
        return indeterminado("valor de d20 ausente ou fora de 1–20")
    if modo == "normal" and len(dados_d20) != 1:
        return indeterminado(f"rolagem normal pede 1 d20, vieram {len(dados_d20)}")
    if modo in ("vantagem", "desvantagem") and len(dados_d20) != 2:
        return indeterminado(f"{modo} pede 2 d20, veio {len(dados_d20)}: falta o segundo dado")

    d20 = max(dados_d20) if modo == "vantagem" else min(dados_d20) if modo == "desvantagem" else int(dados_d20[0])
    total = d20 + sum(b.valor for b in bonus_l)
    passos = []
    if modo != "normal":
        passos.append(f"{modo}: d20 {dados_d20} -> usa {d20}")
    passos.append(f"total = {d20} (d20)" + "".join(f" {b.valor:+d} ({b.origem})" for b in bonus_l) + f" = {total}")
    passos.append(f"{nome_alvo} efetiva = {alvo}" + "".join(f" {a.valor:+d} ({a.origem})" for a in ajustes_l)
                  + f" = {alvo_ef}")

    if acao == "ataque" and d20 == 20:
        res, txt = "acerto_critico", f"20 natural: acerto crítico, independente da CA {alvo_ef}."
        fontes = sorted(set(fontes) | {REGRA_1_OU_20})
    elif acao == "ataque" and d20 == 1:
        res, txt = "erro_automatico", "1 natural: o ataque erra automaticamente."
        fontes = sorted(set(fontes) | {REGRA_1_OU_20})
    elif acao == "ataque":
        res = "acerto" if total >= alvo_ef else "erro"
        txt = f"{total} contra CA {alvo_ef}: {'acerta' if res == 'acerto' else 'erra'}."
    else:
        res = "sucesso" if total >= alvo_ef else "falha"
        txt = f"{total} contra CD {alvo_ef}: {res}."
    base["fontes"] = fontes
    return Resultado(d20_usado=d20, total=total, resultado=res, explicacao=txt, passos=passos, **base)
