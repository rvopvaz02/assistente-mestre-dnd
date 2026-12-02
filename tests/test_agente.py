"""Agente embutido de jogada: laço de ferramentas, limites e verificação da saída (modelo falso, sem rede)."""

import json
from types import SimpleNamespace

from mestre.api.servico import RespostaCache, Servico


class FakeAssistant:
    def __init__(self):
        self.perguntas = []

    def ask(self, pergunta, perfil="jogadores"):
        from mestre.rag.answer import Answer
        from mestre.rag.index import Hit
        from mestre.rag.ingest import Chunk

        self.perguntas.append(pergunta)
        c = Chunk("c1", "Half Cover (+2 bonus to AC)", "srd", "SRD 5.2.1 (CC-BY-4.0)", "5.2.1", None, None,
                  "jogadores", "Rules Glossary", "Cover", 179, 179)
        return Answer(pergunta, "A meia-cobertura dá +2 na CA [1].", False, "respondida", [Hit(c, 0.9)], [1], {}, 0.1)


def _pede(*chamadas):
    fcs = [SimpleNamespace(name=n, args=a) for n, a in chamadas]
    return SimpleNamespace(function_calls=fcs, text=None, candidates=[SimpleNamespace(content="turno-do-modelo")])


def _final(d):
    return SimpleNamespace(function_calls=None, text=json.dumps(d, ensure_ascii=False), candidates=[])


class FakeLLM:
    """Devolve as respostas na ordem; guarda o que recebeu para conferir as respostas das ferramentas."""

    def __init__(self, roteiro):
        self.roteiro, self.recebido = list(roteiro), []

    def generate_raw(self, contents, cfg):
        self.recebido.append(list(contents))
        return self.roteiro.pop(0)


FONTE = "SRD 5.2.1 (CC-BY-4.0), Cover, p. 179"


def _servico(tmp_path, llm):
    s = Servico(cache=RespostaCache(tmp_path / "c.sqlite"))
    s.comp.__dict__["assistant"] = FakeAssistant()
    s.comp.__dict__["llm"] = llm
    return s


def _jogada_ok(**extra):
    base = {"acao": "ataque", "d20": 14, "total": 19, "alvo_efetivo": 17,
            "bonus": [{"origem": "declarado", "valor": 5}],
            "ajustes_alvo": [{"origem": "meia-cobertura", "valor": 2, "fonte": FONTE}],
            "resultado": "acerto", "explicacao": "Acertou.", "nao_resolvido": [], "erros": []}
    return {**base, **extra}


def _roteiro_ok(final):
    return [
        _pede(("consultar_regra", {"pergunta": "Quanto a meia-cobertura soma na CA?"})),
        _pede(("calcular_jogada", {"acao": "ataque", "dados_d20": [14], "alvo": 15,
                                   "bonus": [{"origem": "declarado", "valor": 5}],
                                   "ajustes_alvo": [{"origem": "meia-cobertura", "valor": 2, "fonte": FONTE}]})),
        _final(final),
    ]


def test_fluxo_completo_confere(tmp_path):
    llm = FakeLLM(_roteiro_ok(_jogada_ok()))
    s = _servico(tmp_path, llm)
    chamadas = []
    out = s.resolver_jogada("Ataco o goblin atrás de meia-cobertura: 14, +5, CA 15.", None, "rid-1",
                            antes_de_chamar=lambda: chamadas.append(1))
    assert out["verificacao"]["confere"] is True
    assert out["jogada"]["resultado"] == "acerto" and out["jogada"]["total"] == 19
    assert [c["ferramenta"] for c in out["ferramentas"]] == ["consultar_regra", "calcular_jogada"]
    assert len(chamadas) == 3  # uma por volta do modelo: é o que a versão pública conta no teto


def test_numero_inventado_e_corrigido_pelo_rastro(tmp_path):
    llm = FakeLLM(_roteiro_ok(_jogada_ok(total=25, resultado="acerto_critico")))
    out = _servico(tmp_path, llm).resolver_jogada("...", None, "rid-2")
    assert out["verificacao"]["confere"] is False
    assert out["jogada"]["total"] == 19 and out["jogada"]["resultado"] == "acerto"


def test_sem_calculo_fica_indeterminado(tmp_path):
    # o modelo "responde de cabeça" duas vezes, mesmo depois do lembrete
    llm = FakeLLM([_final(_jogada_ok()), _final(_jogada_ok())])
    out = _servico(tmp_path, llm).resolver_jogada("...", None, "rid-3")
    assert out["jogada"]["resultado"] == "indeterminado"


def test_lembrete_faz_calcular(tmp_path):
    teste = {"acao": "teste_resistencia", "d20": 11, "total": 13, "alvo_efetivo": 13, "bonus": [],
             "ajustes_alvo": [], "resultado": "sucesso", "explicacao": "Passou.", "nao_resolvido": [], "erros": []}
    llm = FakeLLM([_final(teste),  # pulou a ferramenta: recebe o lembrete
                   _pede(("calcular_jogada", {"acao": "teste_resistencia", "dados_d20": [11], "alvo": 13,
                                              "bonus": [{"origem": "declarado", "valor": 2}]})),
                   _final({**teste, "bonus": [{"origem": "declarado", "valor": 2}]})])
    out = _servico(tmp_path, llm).resolver_jogada("CD 13: rolei 11 e tenho +2.", None, "rid-6")
    assert out["jogada"]["resultado"] == "sucesso" and out["verificacao"]["confere"] is True


def test_limite_de_consultas(tmp_path):
    cinco = [("consultar_regra", {"pergunta": f"regra {i}?"}) for i in range(5)]
    llm = FakeLLM([_pede(*cinco), _final({"resultado": "indeterminado"}), _final({"resultado": "indeterminado"})])
    s = _servico(tmp_path, llm)
    out = s.resolver_jogada("...", None, "rid-4")
    assert len(s.comp.assistant.perguntas) == 4
    assert [c["status"] for c in out["ferramentas"]].count("erro") == 1


def test_saida_fora_do_contrato(tmp_path):
    llm = FakeLLM([SimpleNamespace(function_calls=None, text="Acho que acertou!", candidates=[])] * 2)
    out = _servico(tmp_path, llm).resolver_jogada("...", None, "rid-5")
    assert out["jogada"]["resultado"] == "indeterminado"
    assert "fora do contrato" in out["jogada"]["erros"][0]
