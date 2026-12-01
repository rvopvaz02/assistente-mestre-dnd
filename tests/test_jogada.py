from mestre.regras.jogada import REGRA_1_OU_20, calcular_jogada

FONTE = "Livro do Jogador D&D 5e (PT-BR), Cobertura, p. 198"


def test_ataque_com_meia_cobertura_erra_por_um():
    r = calcular_jogada("ataque", [14], 15, [{"origem": "declarado", "valor": 2}],
                        [{"origem": "meia-cobertura", "valor": 2, "fonte": FONTE}])
    assert (r.total, r.alvo_efetivo, r.resultado) == (16, 17, "erro")
    assert r.fontes == [FONTE]


def test_empate_acerta():
    assert calcular_jogada("ataque", [12], 15, [{"origem": "b", "valor": 3}]).resultado == "acerto"


def test_20_e_1_naturais_ignoram_a_ca():
    crit = calcular_jogada("ataque", [20], 30)
    assert crit.resultado == "acerto_critico" and REGRA_1_OU_20 in crit.fontes
    assert calcular_jogada("ataque", [1], 2, [{"origem": "b", "valor": 10}]).resultado == "erro_automatico"


def test_20_natural_nao_e_automatico_em_teste():
    assert calcular_jogada("teste_resistencia", [20], 25).resultado == "falha"


def test_vantagem_e_desvantagem():
    assert calcular_jogada("ataque", [3, 17], 15, modo="vantagem").d20_usado == 17
    assert calcular_jogada("ataque", [3, 17], 15, modo="desvantagem").resultado == "erro"


def test_vantagem_sem_segundo_dado_fica_indeterminado():
    r = calcular_jogada("ataque", [17], 15, modo="vantagem")
    assert r.resultado == "indeterminado" and "segundo dado" in r.explicacao


def test_d20_invalido():
    assert calcular_jogada("teste_habilidade", [21], 10).resultado == "indeterminado"
