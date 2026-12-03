import pytest

from highlights.honesty import claims, clean_publication, prove, told, trim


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
                      "hashtags": ["#Onimusha"], "hook": "", "covers": [{"text": "CARA A CARA"}], "feitos": []}
    assert clean_publication({"titles": ["No hit"]}, "A virada")["titles"] == ["A virada"]


def test_feito_verdadeiro_fica():
    pub = {"titles": ["Venci o boss sem tomar dano", "Passei de primeira"], "hook": "Zero dano", "hashtags": ["#NoDamage"]}
    result = clean_publication(pub, proven={"sem tomar dano"})
    assert result["titles"] == ["Venci o boss sem tomar dano"] and result["hook"] == "Zero dano"
    assert result["hashtags"] == ["#NoDamage"]


@pytest.mark.parametrize("request_text, expected", [
    ("venci esse boss de primeira", {"de primeira"}),
    ("Matei o boss sem tomar dano, quero os melhores golpes", {"sem tomar dano"}),
    ("não morri nenhuma vez", {"sem morrer"}),
    ("quero só cenas sem tomar dano", set()),
    ("lutas sem tomar dano", set()),
    ("pegue os trechos em que não tomei dano", set()),
])
def test_contar_e_diferente_de_pedir(request_text, expected):
    assert told(request_text) == expected


def test_medicao_vence_o_relato():
    proven, warnings = prove({"sem tomar dano": False, "sem morrer": True}, "venci sem tomar dano e de primeira")
    assert proven == {"sem morrer", "de primeira"} and len(warnings) == 1
    assert prove({"sem tomar dano": None, "sem morrer": None}, "venci sem tomar dano") == ({"sem tomar dano"}, [])
