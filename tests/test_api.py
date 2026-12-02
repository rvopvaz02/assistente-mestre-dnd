import pytest
from fastapi.testclient import TestClient

from mestre.api import app as app_mod
from mestre.api.idempotencia import IdempotencyStore
from mestre.api.servico import RespostaCache, normalizar
from mestre.llm import QuotaExhausted
from mestre.rag.answer import Answer
from mestre.rag.index import Hit
from mestre.rag.ingest import Chunk


class FakeAssistant:
    def __init__(self):
        self.calls = 0
        self.fail: Exception | None = None

    def ask(self, pergunta, perfil="jogadores"):
        self.calls += 1
        if self.fail:
            raise self.fail
        c = Chunk("c1", "meia-cobertura +2", "t", "Livro", "1", None, None, "jogadores", "", "Cobertura", 198, 196)
        return Answer(pergunta, "A meia-cobertura dá +2 [1].", False, "respondida", [Hit(c, 0.9)], [1], {}, 0.1, 10, 5)


@pytest.fixture(scope="module")
def _api():
    # Um único TestClient por módulo: o gerenciador de sessões do MCP só pode ser aberto uma vez por processo.
    with TestClient(app_mod.app, base_url="http://127.0.0.1:8000") as c:  # "with" roda o lifespan (necessário para o MCP)
        yield c


@pytest.fixture
def client(_api, tmp_path, monkeypatch):
    monkeypatch.delenv("MESTRE_API_KEY", raising=False)
    fake = FakeAssistant()
    app_mod.app.state.comp.__dict__["assistant"] = fake
    app_mod.app.state.idem = IdempotencyStore(tmp_path / "idem.sqlite")
    app_mod.app.state.servico.cache = RespostaCache(tmp_path / "cache.sqlite")
    yield _api, fake
    app_mod.app.state.comp.__dict__.pop("assistant", None)


def test_pergunta_com_fonte_e_correlacao(client):
    c, _ = client
    r = c.post("/v1/perguntar", json={"pergunta": "meia-cobertura?"}, headers={"X-Request-ID": "abc123"})
    assert r.status_code == 200 and r.headers["X-Request-ID"] == "abc123"
    body = r.json()
    assert body["status"] == "ok" and body["request_id"] == "abc123"
    assert body["fontes"][0]["citacao"].endswith("p. 198")


def test_idempotencia_nao_reprocessa(client):
    c, fake = client
    h = {"Idempotency-Key": "k1"}
    r1 = c.post("/v1/perguntar", json={"pergunta": "meia-cobertura?"}, headers=h)
    r2 = c.post("/v1/perguntar", json={"pergunta": "meia-cobertura?"}, headers=h)
    assert r1.json() == r2.json() and r2.headers.get("Idempotent-Replay") == "true"
    assert fake.calls == 1


def test_idempotencia_conflito(client):
    c, _ = client
    c.post("/v1/perguntar", json={"pergunta": "meia-cobertura?"}, headers={"Idempotency-Key": "k2"})
    r = c.post("/v1/perguntar", json={"pergunta": "outra coisa?"}, headers={"Idempotency-Key": "k2"})
    assert r.status_code == 409 and r.json()["codigo"] == "idempotencia_conflito"


def test_cota_esgotada_vira_503_e_nao_grava(client):
    c, fake = client
    fake.fail = QuotaExhausted("PerDay")
    h = {"Idempotency-Key": "k3"}
    r = c.post("/v1/perguntar", json={"pergunta": "meia-cobertura?"}, headers=h)
    assert r.status_code == 503 and r.json()["tentar_novamente"] and r.headers["Retry-After"]
    fake.fail = None
    assert c.post("/v1/perguntar", json={"pergunta": "meia-cobertura?"}, headers=h).status_code == 200


def test_autenticacao(client, monkeypatch):
    c, _ = client
    monkeypatch.setenv("MESTRE_API_KEY", "segredo123")
    assert c.post("/v1/perguntar", json={"pergunta": "x?x"}).status_code == 401
    ok = c.post("/v1/perguntar", json={"pergunta": "x?x"}, headers={"Authorization": "Bearer segredo123"})
    assert ok.status_code == 200
    assert c.get("/v1/saude").status_code == 200  # saúde fica aberta para o healthcheck


def test_validacao_do_contrato(client):
    c, _ = client
    r = c.post("/v1/perguntar", json={"pergunta": "x", "perfil": "rei"})
    assert r.status_code == 422


def test_cache_reaproveita_pergunta_equivalente(client):
    c, fake = client
    r1 = c.post("/v1/perguntar", json={"pergunta": "Meia-cobertura?"}).json()
    r2 = c.post("/v1/perguntar", json={"pergunta": "meia cobertura"}, headers={"X-Request-ID": "rid2"}).json()
    assert fake.calls == 1 and r2["cache"] is True and not r1["cache"]
    assert r2["request_id"] == "rid2" and r2["resposta"] == r1["resposta"]


def test_cache_separa_perfis(client):
    c, fake = client
    c.post("/v1/perguntar", json={"pergunta": "meia-cobertura?"})
    c.post("/v1/perguntar", json={"pergunta": "meia-cobertura?", "perfil": "mestre"})
    assert fake.calls == 2


def test_erro_nao_entra_no_cache(client):
    c, fake = client
    fake.fail = QuotaExhausted("PerDay")
    assert c.post("/v1/perguntar", json={"pergunta": "meia-cobertura?"}).status_code == 503
    fake.fail = None
    assert c.post("/v1/perguntar", json={"pergunta": "meia-cobertura?"}).json()["cache"] is False


def test_normalizar():
    assert normalizar("  Meia-Cobertura, CAÍDO? ") == "meia cobertura caido"


def test_rota_calcular(client):
    c, _ = client
    r = c.post("/v1/jogada/calcular", json={"acao": "ataque", "dados_d20": [14], "alvo": 15,
                                            "ajustes_alvo": [{"origem": "meia-cobertura", "valor": 2}]})
    assert r.status_code == 200 and r.json()["resultado"] == "erro" and r.json()["alvo_efetivo"] == 17
    assert c.post("/v1/jogada/calcular", json={"acao": "ataque", "dados_d20": [], "alvo": 15}).status_code == 422


# ---------- MCP: protocolo real, pelo HTTP ----------

MCP_H = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def _mcp(c, method, params=None, headers=None, i=1):
    body = {"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}}
    return c.post("/mcp", json=body, headers={**MCP_H, **(headers or {})})


def _init(c, headers=None):
    return _mcp(c, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "teste", "version": "0"}}, headers)


def test_mcp_lista_so_as_duas_ferramentas(client):
    c, _ = client
    assert _init(c).status_code == 200
    tools = _mcp(c, "tools/list", i=2).json()["result"]["tools"]
    assert sorted(t["name"] for t in tools) == ["calcular_jogada", "consultar_regra"]


def test_mcp_consultar_regra_usa_perfil_jogadores_e_repassa_rid(client):
    c, fake = client
    _init(c)
    r = _mcp(c, "tools/call", {"name": "consultar_regra",
                               "arguments": {"pergunta": "meia-cobertura?", "request_id": "j1"}}, i=3).json()
    out = r["result"]["structuredContent"]
    assert out["status"] == "ok" and out["request_id"] == "j1" and out["fontes"][0]["citacao"].endswith("p. 198")


def test_mcp_erro_vira_resultado_estruturado(client):
    c, fake = client
    fake.fail = QuotaExhausted("PerDay")
    _init(c)
    r = _mcp(c, "tools/call", {"name": "consultar_regra", "arguments": {"pergunta": "meia-cobertura?"}}, i=4).json()
    assert r["result"]["structuredContent"]["codigo"] == "cota_llm_esgotada"


def test_mcp_calcular(client):
    c, _ = client
    _init(c)
    args = {"acao": "ataque", "dados_d20": [20], "alvo": 25, "request_id": "j2"}
    out = _mcp(c, "tools/call", {"name": "calcular_jogada", "arguments": args}, i=5).json()["result"]["structuredContent"]
    assert out["resultado"] == "acerto_critico" and out["request_id"] == "j2"


def test_mcp_exige_token_quando_configurado(client, monkeypatch):
    c, _ = client
    monkeypatch.setenv("MESTRE_API_KEY", "segredo123")
    assert _init(c).status_code == 401
    assert _init(c, {"Authorization": "Bearer segredo123"}).status_code == 200


def test_mcp_recusa_host_estranho(client):
    # Proteção contra DNS rebinding: um site malicioso aberto no navegador não alcança o /mcp local.
    c, _ = client
    assert _init(c, {"Host": "evil.example"}).status_code == 421


def test_idempotencia_com_repeticao_simultanea(client):
    # Duas chamadas com a mesma chave chegando juntas: só uma executa, a outra recebe a resposta gravada.
    import threading
    import time as _t

    c, fake = client
    orig = fake.ask

    def devagar(*a, **k):
        _t.sleep(0.3)
        return orig(*a, **k)

    fake.ask = devagar
    out = []
    h = {"Idempotency-Key": "k-simultanea"}
    ths = [threading.Thread(target=lambda: out.append(c.post("/v1/perguntar", json={"pergunta": "meia-cobertura?"},
                                                             headers=h))) for _ in range(2)]
    [th.start() for th in ths]
    [th.join() for th in ths]
    assert fake.calls == 1 and sorted(r.headers.get("Idempotent-Replay", "") for r in out) == ["", "true"]


def test_rastro_e_verificacao_pela_api(client):
    c, _ = client
    _init(c)
    _mcp(c, "tools/call", {"name": "consultar_regra",
                           "arguments": {"pergunta": "meia-cobertura?", "request_id": "r1"}}, i=10)
    _mcp(c, "tools/call", {"name": "calcular_jogada", "arguments": {
        "acao": "ataque", "dados_d20": [14], "alvo": 15, "request_id": "r1",
        "ajustes_alvo": [{"origem": "meia-cobertura", "valor": 2,
                          "fonte": "Livro do Jogador D&D 5e (PT-BR), Cobertura, p. 198"}]}}, i=11)
    tr = c.get("/v1/rastro/r1").json()
    assert len(tr["consultas"]) == 1 and tr["calculos"][-1]["resultado"] == "erro"
    # o agente "arredonda" para acerto: a verificação corrige pelo cálculo real
    v = c.post("/v1/jogada/verificar", json={"request_id": "r1", "jogada": {
        "resultado": "acerto", "total": 14, "alvo_efetivo": 17, "ajustes_alvo": []}}).json()
    assert v["jogada"]["resultado"] == "erro" and not v["verificacao"]["confere"]


def test_componente_pesado_construido_uma_vez_com_threads_simultaneas(monkeypatch):
    # Reproduz a falha da publicação: aquecimento e 1ª pergunta construindo o índice ao mesmo tempo.
    import threading
    import time as _t

    import mestre.rag.answer as answer_mod
    import mestre.rag.index as index_mod
    import mestre.rag.ingest as ingest_mod
    from mestre.api.servico import Components

    construcoes = []

    class IndiceLento:
        def __init__(self, chunks):
            construcoes.append(1)
            _t.sleep(0.3)

    monkeypatch.setattr(index_mod, "HybridIndex", IndiceLento)
    monkeypatch.setattr(ingest_mod, "load_chunks", lambda: [])
    monkeypatch.setattr(answer_mod, "RulesAssistant", lambda idx, llm: ("assistente", idx))
    comp = Components()
    comp.__dict__["llm"] = None
    vistos = []
    ths = [threading.Thread(target=lambda: vistos.append(comp.assistant)) for _ in range(4)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    assert len(construcoes) == 1 and len({id(v) for v in vistos}) == 1
