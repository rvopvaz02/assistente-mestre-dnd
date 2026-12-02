import pytest
from fastapi.testclient import TestClient

from mestre.api import publico
from mestre.api.servico import RespostaCache
from mestre.rag.answer import Answer
from mestre.rag.index import Hit
from mestre.rag.ingest import Chunk


class FakeAssistant:
    def __init__(self):
        self.perfis = []

    def ask(self, pergunta, perfil="jogadores"):
        self.perfis.append(perfil)
        c = Chunk("c1", "Half Cover (+2 bonus to AC)", "srd", "SRD 5.2.1 (CC-BY-4.0)", "5.2.1", None, None,
                  "jogadores", "Rules Glossary", "Cover", 179, 179)
        return Answer(pergunta, "A meia-cobertura dá +2 na CA [1].", False, "respondida", [Hit(c, 0.9)], [1], {}, 0.1)


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.setattr(publico, "LIMITE_MIN", 3)
    monkeypatch.setattr(publico, "LIMITE_DIA", 5)
    monkeypatch.setattr(publico, "TETO_LLM_DIA", 2)
    fake = FakeAssistant()
    publico.app.state.servico.comp.__dict__["assistant"] = fake
    publico.app.state.servico.cache = RespostaCache(tmp_path / "c.sqlite")
    publico.app.state.limites = publico.Limitador()
    c = TestClient(publico.app)
    yield c, fake
    publico.app.state.servico.comp.__dict__.pop("assistant", None)


def _perg(c, q, ip="1.1.1.1"):
    return c.post("/v1/perguntar", json={"pergunta": q}, headers={"X-Forwarded-For": f"{ip}, 10.0.0.1"})


def test_responde_com_fonte_e_sempre_como_jogadores(cli):
    c, fake = cli
    r = _perg(c, "meia-cobertura?")
    assert r.status_code == 200 and r.json()["fontes"][0]["citacao"].endswith("p. 179")
    assert fake.perfis == ["jogadores"]
    # campo extra "perfil" não tem efeito: o modelo público nem tem esse campo
    c.post("/v1/perguntar", json={"pergunta": "regra secreta?", "perfil": "mestre"})
    assert set(fake.perfis) == {"jogadores"}


def test_limite_por_minuto_por_pessoa(cli):
    c, _ = cli
    assert all(_perg(c, f"pergunta {i}?").status_code != 429 for i in range(3))
    r = _perg(c, "mais uma?")
    assert r.status_code == 429 and r.json()["codigo"] == "limite_de_uso"
    assert _perg(c, "outra pessoa?", ip="2.2.2.2").status_code != 429  # outro IP não é afetado


def test_teto_diario_do_llm_nao_conta_cache(cli):
    c, _ = cli
    assert _perg(c, "regra um?", ip="3.3.3.3").status_code == 200
    assert _perg(c, "regra dois?", ip="4.4.4.4").status_code == 200
    r = _perg(c, "regra três?", ip="5.5.5.5")
    assert r.status_code == 503 and r.json()["codigo"] == "teto_diario"
    assert _perg(c, "regra um?", ip="6.6.6.6").json()["cache"] is True  # do cache: passa mesmo no teto


def test_pergunta_longa_recusada(cli):
    c, _ = cli
    assert _perg(c, "x" * 301).status_code == 422


def test_rotas_privadas_nao_existem(cli):
    c, _ = cli
    for rota in ("/mcp", "/v1/transcrever", "/v1/mesa", "/v1/rastro/x", "/v1/jogada/verificar"):
        assert c.post(rota, json={}).status_code in (404, 405)


def test_pagina_e_calculo(cli):
    c, _ = cli
    p = c.get("/")
    assert p.status_code == 200 and "SRD 5.2.1" in p.text and "creativecommons.org" in p.text
    r = c.post("/v1/jogada/calcular", json={"acao": "ataque", "dados_d20": [20], "alvo": 30})
    assert r.json()["resultado"] == "acerto_critico"
