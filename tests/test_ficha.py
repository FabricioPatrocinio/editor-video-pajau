from highlights import ficha


def test_ficha_guarda_versao_e_opcoes(tmp_path):
    review = {"aspect": "9:16", "hook": "ELE NÃO ESCAPA"}
    items = [{"start": 10.0, "end": 12.5, "kind": "amostra"}, {"start": 0.0, "end": 30.0}]
    covers = {"selected": 2, "covers": [{"text": "A", "color": "ciano"}, {"text": "O *GIGANTE*", "color": "vermelho",
                                                                            "shown": "amarelo", "font": "anton"}]}
    card = ficha.build(review, items, {"layout": "jogo", "zoom": 35, "smart": False, "corner": "x"}, covers, 0.4)
    assert card["versao"] == ficha.code_mark() and len(card["versao"]) == 10
    assert card["duracao"] == 32.5 and card["abre_com_previa"] and card["gancho"]
    assert card["short"] == {"layout": "jogo", "zoom": 35, "smart": False}
    assert card["capa"] == {"texto": "O GIGANTE", "cor": "amarelo", "fonte": "anton"}  # a cor que saiu na imagem
    ficha.save(tmp_path, card)
    assert ficha.load(tmp_path) == card


def test_corte_antigo_e_versao_desconhecida(tmp_path):
    assert ficha.load(tmp_path) == {"versao": "desconhecida"}


def test_mesmo_codigo_mesma_marca():
    assert ficha.code_mark() == ficha.code_mark()
