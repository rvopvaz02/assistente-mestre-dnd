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
    # Encanamento interno do agente: o rastro mostraria as perguntas de outras pessoas.
    for rota in ("/v1/rastro/x", "/v1/jogada/verificar"):
        assert c.post(rota, json={}).status_code in (404, 405)


def test_pagina_e_calculo(cli):
    c, _ = cli
    p = c.get("/")
    assert p.status_code == 200 and "SRD 5.2.1" in p.text and "creativecommons.org" in p.text
    assert all(rota in p.text for rota in ("/v1/transcrever", "/v1/mesa", "/v1/jogada/resolver"))
    r = c.post("/v1/jogada/calcular", json={"acao": "ataque", "dados_d20": [20], "alvo": 30})
    assert r.json()["resultado"] == "acerto_critico"


# ---------- voz, foto da mesa, jogada e MCP (o que a versão local tem) ----------

def _wav(segundos: float) -> bytes:
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * segundos))
    return buf.getvalue()


class FakeTranscriber:
    def __init__(self):
        self.chamadas = 0

    def transcribe(self, path, prompt=None):
        from types import SimpleNamespace

        self.chamadas += 1
        return SimpleNamespace(text="quanto a meia cobertura soma na CA", seconds_audio=1.0,
                               seconds_processing=0.2, device="cpu")


def test_transcrever_e_recusa_audio_longo(cli, monkeypatch):
    c, _ = cli
    fake = FakeTranscriber()
    publico.app.state.servico.comp.__dict__["transcriber"] = fake
    monkeypatch.setattr(publico, "MAX_AUDIO_S", 2)
    try:
        r = c.post("/v1/transcrever", files={"audio": ("g.wav", _wav(1), "audio/wav")})
        assert r.status_code == 200 and r.json()["texto"].startswith("quanto")
        r = c.post("/v1/transcrever", files={"audio": ("g.wav", _wav(3), "audio/wav")})
        assert r.status_code == 422 and fake.chamadas == 1  # recusado antes de transcrever
    finally:
        publico.app.state.servico.comp.__dict__.pop("transcriber", None)


def test_foto_da_mesa_conta_no_teto(cli):
    from types import SimpleNamespace

    c, _ = cli
    llm = SimpleNamespace(generate=lambda *a, **k: SimpleNamespace(
        text='{"dados": [{"tipo": "d20", "valor": 14, "cor": "azul", "confianca": "alta"}]}',
        input_tokens=1, output_tokens=1, latency_s=0.1))
    publico.app.state.servico.comp.__dict__["vision_llm"] = llm
    from PIL import Image
    import io

    img = io.BytesIO()
    Image.new("RGB", (20, 20)).save(img, format="JPEG")
    try:
        r = c.post("/v1/mesa", files={"foto": ("m.jpg", img.getvalue(), "image/jpeg")})
        assert r.status_code == 200 and r.json()["dados"][0]["valor"] == 14
        assert c.get("/v1/saude").json()["chamadas_llm_hoje"] == 1
    finally:
        publico.app.state.servico.comp.__dict__.pop("vision_llm", None)


def test_jogada_resolver_respeita_teto(cli):
    from test_agente import FakeLLM, _jogada_ok, _roteiro_ok

    c, _ = cli
    publico.app.state.servico.comp.__dict__["llm"] = FakeLLM(_roteiro_ok(_jogada_ok()))
    try:
        # teto do fixture = 2 chamadas; o agente precisa de 3 voltas + 1 consulta: para no teto, sem inventar
        r = c.post("/v1/jogada/resolver", json={"texto": "Ataco o goblin atrás de meia-cobertura."})
        assert r.status_code == 503 and r.json()["codigo"] == "teto_diario"
    finally:
        publico.app.state.servico.comp.__dict__.pop("llm", None)


def test_jogada_resolver_ok(cli, monkeypatch):
    from test_agente import FakeLLM, _jogada_ok, _roteiro_ok

    c, _ = cli
    monkeypatch.setattr(publico, "TETO_LLM_DIA", 10)
    publico.app.state.servico.comp.__dict__["llm"] = FakeLLM(_roteiro_ok(_jogada_ok()))
    try:
        r = c.post("/v1/jogada/resolver", json={"texto": "Ataco o goblin atrás de meia-cobertura.",
                                                "rolagem": {"dados": [{"tipo": "d20", "valor": 14}]}})
        d = r.json()
        assert r.status_code == 200 and d["verificacao"]["confere"] and d["jogada"]["total"] == 19
    finally:
        publico.app.state.servico.comp.__dict__.pop("llm", None)


def test_mcp_publico(cli, monkeypatch):
    c, fake = cli
    monkeypatch.setenv("MESTRE_AQUECER", "0")
    h = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    with TestClient(publico.app, base_url="http://127.0.0.1:8000") as m:
        init = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}
        assert m.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": init},
                      headers=h).status_code == 200
        r = m.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "consultar_regra", "arguments": {"pergunta": "meia-cobertura?"}}}).json()
        assert r["result"]["structuredContent"]["status"] == "ok" and fake.perfis == ["jogadores"]
        # Host estranho continua barrado (DNS rebinding)
        assert m.post("/mcp", json={}, headers={**h, "Host": "malicioso.com"}).status_code in (403, 421)
