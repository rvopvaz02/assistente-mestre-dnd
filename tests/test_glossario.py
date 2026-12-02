from mestre.rag.glossario import expandir


def test_expande_termos_do_jogo():
    out = expandir("Quanto a meia-cobertura soma na CA?")
    assert "half cover" in out and "armor class" in out and out.startswith("Quanto a meia-cobertura")


def test_termo_longo_consome_o_curto():
    out = expandir("Ganho pontos de vida temporários?")
    assert "temporary hit points" in out and "(hit points" not in out


def test_sem_acento_e_sem_hifen():
    assert "prone" in expandir("estou caido") and "half cover" in expandir("meia cobertura")


def test_sem_termo_conhecido_fica_igual():
    assert expandir("Qual é o nome do dragão?") == "Qual é o nome do dragão?"


def test_nao_casa_pedaco_de_palavra():
    assert "armor class" not in expandir("cada caso")  # "ca" só como palavra inteira
