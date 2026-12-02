"""Contrato v1 entre os três processos (n8n, Hermes e esta API).

Regras do contrato
- Toda requisição pode mandar `X-Request-ID`; a API devolve o mesmo id (ou gera um) no corpo e no
  cabeçalho. É o identificador de correlação que atravessa n8n -> Hermes -> API.
- Todo POST aceita `Idempotency-Key`. Repetir a mesma chave com o mesmo corpo devolve a resposta
  gravada, sem reprocessar (cabeçalho `Idempotent-Replay: true`). Mesma chave com corpo diferente -> 409.
- `status` é sempre um destes: "ok", "abstencao", "erro". Quem chama decide o que fazer com cada um;
  "abstencao" não é erro: é o assistente dizendo que a regra não está no material.
- Mudanças incompatíveis exigem /v2. Campos novos opcionais podem entrar em /v1.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Status = Literal["ok", "abstencao", "erro"]


class Fonte(BaseModel):
    ref: int = Field(description="número usado na citação, ex.: [1]")
    citacao: str = Field(description="livro, seção e página")
    modalidade: Literal["texto", "visao"] = "texto"


class PerguntaIn(BaseModel):
    pergunta: str = Field(min_length=3, max_length=1000)
    perfil: Literal["jogadores", "mestre"] = "jogadores"


class PerguntaOut(BaseModel):
    request_id: str
    status: Status
    resposta: str
    motivo: str = ""
    fontes: list[Fonte] = []
    latencia_s: float
    tokens: dict = {}
    cache: bool = Field(False, description="true = resposta reaproveitada do cache de regras, sem chamar o LLM")


class AjusteIn(BaseModel):
    origem: str = Field(min_length=1, max_length=100)
    valor: int = Field(ge=-30, le=30)
    fonte: str = Field("", max_length=300, description="citação vinda do RAG; vazio = declarado na narração")


class JogadaIn(BaseModel):
    acao: Literal["ataque", "teste_habilidade", "teste_resistencia"]
    dados_d20: list[int] = Field(min_length=1, max_length=2, description="1 d20, ou 2 com vantagem/desvantagem")
    alvo: int = Field(ge=1, le=40, description="CA (ataque) ou CD (testes) informada, sem ajustes")
    bonus: list[AjusteIn] = Field(default_factory=list, max_length=10)
    ajustes_alvo: list[AjusteIn] = Field(default_factory=list, max_length=10)
    modo: Literal["normal", "vantagem", "desvantagem"] = "normal"


class ResolverIn(BaseModel):
    """Mesma entrada do webhook do n8n: narração da jogada e, opcionalmente, a leitura da foto da mesa."""
    texto: str = Field(min_length=3, max_length=500)
    rolagem: dict | None = Field(None, description='ex.: {"dados": [{"tipo": "d20", "valor": 14}]} (de /v1/mesa)')


class VerificarIn(BaseModel):
    request_id: str = Field(min_length=1, max_length=100)
    jogada: dict
    hermes_sessao: str = Field("", max_length=100, description="X-Hermes-Session-Id da chamada ao agente (para o traço)")


class TranscricaoOut(BaseModel):
    request_id: str
    status: Status
    texto: str
    duracao_audio_s: float
    latencia_s: float
    dispositivo: str


class Dado(BaseModel):
    tipo: str
    valor: int | None = None
    cor: str | None = None
    confianca: str | None = None


class MesaOut(BaseModel):
    request_id: str
    status: Status
    dados: list[Dado] = []
    soma: int = 0
    miniaturas: list[dict] = []
    mapa: dict = {}
    observacoes: str = ""
    latencia_s: float


class Saude(BaseModel):
    status: Literal["ok", "degradado"]
    versao: str
    componentes: dict[str, str]


class Erro(BaseModel):
    request_id: str
    status: Literal["erro"] = "erro"
    codigo: str
    mensagem: str
    tentar_novamente: bool = False
