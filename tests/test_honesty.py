import pytest

from highlights.honesty import claims, clean_publication, trim


@pytest.mark.parametrize("text", [
    "Venci o boss SEM TOMAR DANO", "Sem levar nenhum golpe!", "No Damage", "#nohit", "NO-HIT", "hitless", "Zero mortes",
    "Passei de primeira", "First try", "Não morri nenhuma vez", "sem perder vida", "Invicto", "semdano"])
def test_feito_que_a_montagem_nao_prova(text):
    assert claims(text)


@pytest.mark.parametrize("text", [
    "Ele não cai!", "SEM RECUAR!", "O golpe final no boss vermelho", "Fuga insana da polícia no GTA 6", "Dano absurdo!",
    "Morri e voltei mais forte", "Minha primeira vez em Vice City", "Gol no último minuto", "Sem freio na contramão"])
def test_frase_honesta_passa(text):
    assert not claims(text)


def test_tira_so_a_alegacao():
    assert trim("Onimusha: o duelo contra Dohatsu-ten (No Damage)") == "Onimusha: o duelo contra Dohatsu-ten"
    assert trim("Venci o boss sem tomar dano") == "Venci o boss"
    assert trim("Sem dano!") == ""


def test_publicacao_inteira():
    result = clean_publication({
        "titles": ["No damage!", "Dohatsu-ten: a virada"], "description": "Duelo até o fim. Não tomei nenhum golpe! Comenta aí.",
        "hashtags": ["#Onimusha", "#NoDamage"], "hook": "Sem tomar dano", "covers": [{"text": "ZERO DANO"}, {"text": "CARA A CARA"}]})
    assert result == {"titles": ["Dohatsu-ten: a virada"], "description": "Duelo até o fim. Comenta aí.",
                      "hashtags": ["#Onimusha"], "hook": "", "covers": [{"text": "CARA A CARA"}]}
    assert clean_publication({"titles": ["No hit"]}, "A virada")["titles"] == ["A virada"]
