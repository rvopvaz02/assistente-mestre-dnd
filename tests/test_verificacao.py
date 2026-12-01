from mestre.regras.verificacao import Rastro, verificar_jogada

FONTE = "Livro do Jogador D&D 5e (PT-BR), Cobertura, p. 198"


def _rastro_completo():
    r = Rastro()
    r.consulta("j1", "meia-cobertura?", {"status": "ok", "fontes": [{"citacao": FONTE}]})
    r.calculo("j1", {"resultado": "acerto", "total": 19, "alvo_efetivo": 17, "d20_usado": 14, "fontes": [FONTE]})
    return r.ver("j1")


def test_saida_que_confere_passa_intacta():
    j = {"resultado": "acerto", "total": 19, "alvo_efetivo": 17,
         "ajustes_alvo": [{"origem": "meia-cobertura", "valor": 2, "fonte": FONTE}]}
    v = verificar_jogada(j, _rastro_completo())
    assert v["verificacao"]["confere"] and v["jogada"]["ajustes_alvo"] == j["ajustes_alvo"]


def test_caso_real_api_fora_numeros_de_memoria_sao_removidos():
    # Reproduz a falha observada: API fora, agente diz indeterminado mas inventa total e fonte.
    j = {"resultado": "indeterminado", "total": 22, "alvo_efetivo": 14,
         "ajustes_alvo": [{"origem": "meia-cobertura", "valor": 2, "fonte": FONTE}], "erros": ["MCP call failed"]}
    v = verificar_jogada(j, Rastro().ver("x"))
    out = v["jogada"]
    assert not v["verificacao"]["confere"]
    assert out["resultado"] == "indeterminado" and out["total"] is None and out["alvo_efetivo"] is None
    assert out["ajustes_alvo"] == [] and "meia-cobertura" in out["nao_resolvido"]


def test_resultado_sem_calculo_vira_indeterminado():
    v = verificar_jogada({"resultado": "acerto", "total": 30, "alvo_efetivo": 10}, Rastro().ver("x"))
    assert v["jogada"]["resultado"] == "indeterminado"


def test_conta_divergente_e_corrigida_pelo_calculo_real():
    j = {"resultado": "erro", "total": 18, "alvo_efetivo": 17,
         "ajustes_alvo": [{"origem": "meia-cobertura", "valor": 2, "fonte": FONTE}]}
    v = verificar_jogada(j, _rastro_completo())
    assert v["jogada"]["resultado"] == "acerto" and v["jogada"]["total"] == 19
    assert any("total" in d for d in v["verificacao"]["divergencias"])


def test_fonte_inventada_sai():
    j = {"resultado": "acerto", "total": 19, "alvo_efetivo": 17,
         "ajustes_alvo": [{"origem": "bênção", "valor": 1, "fonte": "Livro, Bênção, p. 999"}]}
    v = verificar_jogada(j, _rastro_completo())
    assert v["jogada"]["ajustes_alvo"] == [] and "bênção" in v["jogada"]["nao_resolvido"]


def test_rastro_limita_tamanho():
    r = Rastro(max_ids=2)
    for rid in ("a", "b", "c"):
        r.calculo(rid, {"resultado": "acerto"})
    assert r.ver("a")["calculos"] == [] and r.ver("c")["calculos"]


def test_rastro_guarda_sessao_do_hermes():
    r = Rastro()
    r.sessao("j9", "api-abc")
    r.calculo("j9", {"resultado": "erro"})
    assert r.ver("j9")["hermes_sessao"] == "api-abc"
