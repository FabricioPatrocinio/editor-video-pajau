"""Meta de monetização (#59), com um YouTube de mentira."""
from datetime import date
from urllib.parse import parse_qs, urlparse

import httpx

from highlights import goal, learn
from tests.test_learn import connect


def youtube(rows_by_metric, subs=800, born="2026-01-01", fail=""):
    def api(request):
        if request.url.path.endswith("/channels"):
            return httpx.Response(200, json={"items": [{"statistics": {"subscriberCount": str(subs)}, "snippet": {"publishedAt": born + "T00:00:00Z"}}]})
        query = {k: v[0] for k, v in parse_qs(urlparse(str(request.url)).query).items()}
        if fail and fail in query["metrics"]:
            return httpx.Response(500)
        days = (date.fromisoformat(query["endDate"]) - date.fromisoformat(query["startDate"])).days + 1
        rows = rows_by_metric[query["metrics"]](days)
        names = (["creatorContentType"] if "dimensions" in query else []) + query["metrics"].split(",")
        return httpx.Response(200, json={"columnHeaders": [{"name": n} for n in names], "rows": rows})
    return httpx.Client(transport=httpx.MockTransport(api))


ROWS = {"estimatedMinutesWatched": lambda days: [["videoOnDemand", 60 * days], ["liveStream", 60 * days],
                                                 ["shorts", 999999]],  # horas de Short: muitas, e não contam
        "engagedViews": lambda days: [["shorts", 1000 * days], ["videoOnDemand", 5]],
        "subscribersGained,subscribersLost": lambda days: [[30, 2]]}


def test_horas_de_short_nao_contam_e_falta_o_certo():
    connect()
    today = date(2026, 12, 17)
    numbers = goal.fetch("", youtube(ROWS), today)
    assert numbers["horas"] == 730 and numbers["horas_28"] == 56 and numbers["shorts"] == 90000 and numbers["inscritos"] == 800
    assert numbers["inscritos_28"] == 28 and numbers["erros"] == []
    shown = goal.progress(numbers, today)
    assert shown["etapa"]["nome"] == "Apoio dos fãs" and shown["ritmo"]
    subs, hours, shorts = shown["linhas"]
    assert subs["falta"] == 0 and hours["falta"] == 2270 and hours["quando"] == "no ritmo das últimas 4 semanas, a janela fecha com uns 730 h; para chegar, precisa de uns 8 h por dia"
    assert subs["quando"] == ""
    assert shorts["falta"] == 2910000


def test_nome_do_formato_no_outro_jeito_do_youtube_tambem_conta():
    connect()
    rows = {**ROWS, "estimatedMinutesWatched": lambda days: [["VIDEO_ON_DEMAND", 60 * days], ["LIVE_STREAM", 60 * days], ["SHORTS", 999999]],
            "engagedViews": lambda days: [["SHORTS", 1000 * days], ["VIDEO_ON_DEMAND", 5]]}
    numbers = goal.fetch("", youtube(rows), date(2026, 12, 17))
    assert numbers["horas"] == 730 and numbers["shorts"] == 90000


def test_regra_de_anuncios_muda_sozinha_em_fevereiro():
    numbers = {"inscritos": 1200, "horas": 5000, "shorts": 0, "desde": "2027-01-20"}
    assert goal.progress(numbers, date(2027, 1, 31))["etapa"] is None  # 4.000 h: já passou
    later = goal.progress(numbers, date(2027, 2, 1))
    assert later["etapa"]["horas"] == 8000 and later["linhas"][1]["falta"] == 3000
    assert not later["ritmo"] and later["linhas"][1]["quando"] == ""  # canal com menos de 4 semanas: sem ritmo


def test_parte_que_falha_nao_esconde_as_outras():
    connect()
    numbers = goal.fetch("", youtube(ROWS, fail="engagedViews"), date(2026, 12, 17))
    assert "shorts" not in numbers and numbers["horas"] == 730 and numbers["erros"]
    shorts = goal.progress(numbers, date(2026, 12, 17))["linhas"][2]
    assert shorts["valor"] is None


def test_o_que_mais_aproxima_e_a_linha_da_ia():
    video = lambda title, short, minutes, subs: {"titulo": title, "short": short, "url": "u", "canal": "UC1",
                                                 "analise": {"totais": {"estimatedMinutesWatched": minutes, "subscribersGained": subs}}}
    near = goal.closer([video("Short viral", True, 9000, 12), video("Benkei longo", False, 600, 3), video("Nada", False, 0, 0)])
    assert [v["titulo"] for v in near["horas"]] == ["Benkei longo"] and near["horas"][0]["valor"] == 10.0
    assert near["inscritos"][0]["titulo"] == "Short viral"
    line = goal.context({"perto": near})
    assert "Benkei longo" in line and "Short viral" in line and "não contam" in line
    data = {"videos": [], "metas": {"UC1": {"perto": near}}}
    assert goal.context(None) == "" and learn.summary(data, "UC1")
