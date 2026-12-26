"""Aprender com o canal: linha do tempo da edição, curva de retenção e lições, com um YouTube de mentira."""
import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from highlights import learn, youtube
from highlights.pipeline import chapters
from highlights.web import app as web
from highlights.web import logic

ITEMS = [dict(start=100, end=103, kind="amostra", chapter="a", transition="corte", effect="", impact=0, cinematic=""),
         dict(start=10, end=30, kind="luta", chapter="b", transition="zoom", effect="lenta", impact=20, cinematic=""),
         dict(start=40, end=50, kind="luta", chapter="c", transition="flash", effect="", impact=0, cinematic="vitoria")]


def connect(scope=youtube.SCOPES):
    youtube.save_key(json.dumps({"installed": {"client_id": "id", "client_secret": "s"}}))
    data = youtube._load()
    data["contas"]["UC1"] = {"nome": "Canal", "acesso": "a", "renovar": "r", "vence": time.time() + 999, "escopo": scope}
    youtube._save(data)
    youtube.set_options("", conta="UC1")


def test_linha_do_tempo_bate_com_os_capitulos():
    line = learn.timeline(ITEMS)
    assert [s["de"] for s in line] == [round(t, 2) for t, _ in chapters(ITEMS)]
    slow = line[1]
    assert slow["ate"] - slow["de"] > 20  # a câmera lenta deixa o trecho mais longo
    assert slow["de"] + 10 < slow["impacto"] < slow["de"] + 11  # o golpe cai 10 s depois do começo do trecho
    assert line[2]["cutscene"] and line[2]["transicao"] == "flash" and line[0]["tipo"] == "amostra"


def curve(drop_at=None, rewatch_at=None):
    """Perde 0,5% por ponto; perde muito num trecho; sobe num ponto (gente revendo)."""
    points, watch = [], 1.0
    for n in range(1, 101):
        ratio = n / 100
        watch -= 0.005 + (0.03 if drop_at and drop_at[0] <= ratio <= drop_at[1] else 0)
        if rewatch_at and abs(ratio - rewatch_at) < 0.005:
            watch += 0.05
        points.append([ratio, round(watch, 4), 0.6])
    return points


def test_analise_acha_onde_sai_e_onde_reve():
    line = learn.timeline(ITEMS)
    total = line[-1]["ate"]
    performance = {"totais": {"views": 200, "engagedViews": 150}, "origens": {"SHORTS": 180},
                   "retencao": curve(drop_at=(line[2]["de"] / total + 0.02, 1.0), rewatch_at=round(line[1]["impacto"] / total, 2))}
    result = learn.analyze(performance, ITEMS, short=True)
    assert result["pronto"] and result["escolheram"] == 0.75
    by_index = {r["indice"]: r for r in result["trechos"]}
    assert by_index[2]["perda"] > 1.5 > by_index[1]["perda"]  # a cutscene do fim é onde mais saem
    assert result["revistos"] and result["revistos"][0]["trecho"] == 1 and result["revistos"][0]["no_golpe"]
    assert learn.analyze({"retencao": []}, ITEMS, True)["pronto"] is False  # YouTube ainda sem a curva


def test_licao_so_com_tres_videos_ou_mais():
    line = learn.timeline(ITEMS)
    total = line[-1]["ate"]
    perf = {"totais": {"views": 100}, "retencao": curve(drop_at=(line[2]["de"] / total + 0.02, 1.0))}
    video = lambda n: {"id": str(n), "short": True, "analise": learn.analyze(perf, ITEMS, True)}
    two = learn.lessons([video(1), video(2)])
    assert len(two) == 1 and "espere chegar a 3" in two[0]["texto"]
    three = learn.lessons([video(1), video(2), video(3)])
    cutscene = next(l for l in three if l.get("marca") == "cutscene")
    assert "sai" in cutscene["texto"] and "mais" in cutscene["texto"] and cutscene["videos"] == 3


def test_gancho_nao_vira_licao_e_short_mede_quem_escolheu_assistir():
    line = learn.timeline(ITEMS)
    perf = {"totais": {"views": 100, "engagedViews": 60}, "retencao": curve(drop_at=(0.0, 0.05))}
    found = learn.lessons([{"id": str(n), "short": True, "analise": learn.analyze(perf, ITEMS, True)} for n in range(3)])
    assert not any(l.get("marca", "").startswith("gancho") for l in found)  # o começo sempre perde mais: não é lição
    assert any("60% escolheram assistir" in l["texto"] for l in found)
    assert not any("%" in l["texto"] and "passa de 1" in l["texto"] for l in found) and line


def test_ia_recebe_o_resumo_do_canal_certo():
    def video(title, views, watched, channel="UC1", short=True):
        return {"titulo": title, "url": "u", "short": short, "canal": channel,
                "analise": {"totais": {"views": views, "averageViewPercentage": watched}, "escolheram": 0.5}}
    data = {"videos": [video("Issen Oni", 1225, 52), video("Dokyo", 1348, 49), video("Daidara", 1186, 32),
                       video("Nue", 994, 30), video("Grande Nue", 731, 28), video("Novo", 0, 0),
                       video("De outro canal", 5000, 90, "UC2")],
            "licoes": [{"formato": "Shorts", "texto": "Câmera lenta: o público sai 77% menos.", "videos": 5}]}
    text = learn.context("9:16", "UC1", data)
    assert text.index("Issen Oni") < text.index("Dokyo") < text.index("Seguraram menos") < text.index("Grande Nue")
    assert "Câmera lenta" in text and "De outro canal" not in text and "Novo" not in text
    assert learn.context("16:9", "UC1", data) == ""  # sem vídeo longo com números: a IA não recebe nada


def test_le_tres_relatorios_e_explica_permissao(tmp_path):
    connect()
    asked = []

    def api(request):
        query = {k: v[0] for k, v in parse_qs(urlparse(str(request.url)).query).items()}
        asked.append(query)
        assert query["filters"] == "video==abc" and query["ids"] == "channel==MINE"
        if query.get("dimensions") == "elapsedVideoTimeRatio":
            return httpx.Response(200, json={"columnHeaders": [{"name": "elapsedVideoTimeRatio"}, {"name": "audienceWatchRatio"},
                                                               {"name": "relativeRetentionPerformance"}],
                                             "rows": [[0.01, 1.0, 0.5], [0.02, 0.9, 0.5]]})
        if query.get("dimensions") == "insightTrafficSourceType":
            return httpx.Response(200, json={"columnHeaders": [{"name": "insightTrafficSourceType"}, {"name": "views"}],
                                             "rows": [["SHORTS", 900], ["YT_SEARCH", 40]]})
        if query.get("dimensions") == "day":
            return httpx.Response(200, json={"columnHeaders": [{"name": "day"}, {"name": "views"}], "rows": [["2026-12-01", 7]]})
        return httpx.Response(200, json={"columnHeaders": [{"name": "views"}, {"name": "averageViewPercentage"}],
                                         "rows": [[940, 81.5]]})

    found = learn.fetch("abc", "", httpx.Client(transport=httpx.MockTransport(api)))
    assert found["totais"] == {"views": 940, "averageViewPercentage": 81.5} and found["origens"]["SHORTS"] == 900
    assert found["retencao"] == [[0.01, 1.0, 0.5], [0.02, 0.9, 0.5]] and len(asked) == 4
    assert found["por_dia"] == {"2026-12-01": 7}
    for status, text, message in ((403, "insufficientPermissions", "Dar permissão de estatísticas"),
                                  (403, "accessNotConfigured", "YouTube Analytics API")):
        refuse = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(status, text=text)))
        with pytest.raises(RuntimeError, match=message):
            learn.fetch("abc", "", refuse)


@pytest.fixture()
def published(tmp_path, monkeypatch):
    monkeypatch.setattr(logic, "OUTPUT_DIR", tmp_path / "output")
    folder = tmp_path / "output" / "live"
    folder.mkdir(parents=True)
    (folder / "project.json").write_text(json.dumps({"video_path": "x.mp4"}))
    (folder / "ia-plan.json").write_text(json.dumps({"approved": [{**i, "id": str(n), "accepted": True, "reason": "r",
                                                                   "confidence": 1} for n, i in enumerate(ITEMS)]}))
    review = logic.load_review(folder)
    logic.save_review(folder, {**review, "aspect": "9:16"})
    (folder / "resultado.json").write_text(json.dumps({"video": "x.mp4", "youtube": {"id": "abc", "titulo": "Meu Short",
                                                                                     "url": "https://youtu.be/abc"}}))
    return folder


def test_tela_mostra_a_curva_e_pede_permissao(published, monkeypatch):
    client = TestClient(web.app, follow_redirects=False)
    connect(scope="https://www.googleapis.com/auth/youtube.upload")  # conectou antes da permissão nova
    page = client.get("/aprendizado").text
    assert "1 vídeo(s) publicados" in page and "Dar permissão de estatísticas" in page and "Ligar a API" in page
    connect()
    line = learn.timeline(ITEMS)
    monkeypatch.setattr(learn, "fetch", lambda video, channel, client=None: {
        "lido_em": time.time(), "totais": {"views": 1234, "averageViewPercentage": 77.0, "likes": 5},
        "origens": {"SHORTS": 1200}, "retencao": curve(rewatch_at=round(line[1]["impacto"] / line[-1]["ate"], 2))})
    answer = client.post("/aprendizado/ler")
    job = web.jobs.JOBS[answer.headers["location"].rsplit("/", 1)[-1]]
    for _ in range(200):
        if job.done or job.error:
            break
        time.sleep(0.02)
    page = client.get("/aprendizado").text
    assert "Meu Short" in page and "1.234 views" in page and "<polyline" in page and "feed de Shorts" in page
    assert "reviram" in page and "Dar permissão de estatísticas" not in page
    assert (published / learn.FILE).exists()  # guardado na pasta do corte: não lê de novo por 12 h


def test_views_na_mesma_idade_sem_inventar_o_que_falta():
    from datetime import date
    days = {"2026-12-01": 100, "2026-12-02": 50, "2026-12-03": 30, "2026-12-05": 10}
    assert learn.at_age(days, date(2026, 12, 20)) == {"1d": 100, "3d": 180, "7d": 190}
    assert learn.at_age(days, date(2026, 12, 5)) == {"1d": 100, "3d": 180}  # o 7º dia ainda não fechou
    assert learn.at_age(days, date(2026, 12, 2)) == {}
    padded = {"2020-01-01": 0, "2020-01-02": 0, "2026-11-30": 0, **days}  # o YouTube manda os dias zerados antes do vídeo
    assert learn.at_age(padded, date(2026, 12, 20)) == {"1d": 100, "3d": 180, "7d": 190}
    assert learn.profile({"por_dia": padded}, {}, [], {}, 0)["dia"] == min(days)
    assert learn.at_age({"2020-01-01": 0, "2026-12-01": 0}, date(2026, 12, 20)) == {}  # agendado: sem idade, não 0 views
    checked = {"2026-11-28": 1, "2026-11-29": 2, **days}  # o dono conferiu o vídeo antes da estreia
    assert learn.at_age(checked, date(2026, 12, 20), min(days)) == {"1d": 100, "3d": 180, "7d": 190}
    assert learn.at_age({"2026-11-28": 1}, date(2026, 12, 20), "2026-12-01T12:00:00-03:00") == {}
    assert learn.at_age(days, date(2026, 12, 20), "2026-12-15") == {"1d": 100, "3d": 180, "7d": 190}  # saiu antes do agendado
    assert learn.length_band(64, True) == "50 a 75 s" and learn.length_band(30, True) == "até 30 s"


def made(n, game, seconds, views, short=True, day="2026-12-01", channel="UC1"):
    return {"id": f"{game}{n}", "titulo": f"{game} {n}", "short": short, "canal": channel, "analise": {"pronto": False},
            "perfil": {"jogo": game.lower(), "jogo_nome": game, "faixa": learn.length_band(seconds, short), "dia": day,
                       "idade": {"3d": views} if views is not None else {}}}


def test_por_jogo_e_duracao_com_regra_dos_tres_e_mistura():
    videos = [made(n, "Onimusha", 40, 300 + n) for n in range(4)] + [made(n, "DMC5", 40, 100) for n in range(3)]
    found = learn.compare_lessons(videos)
    assert len(found) == 1 and "Onimusha têm mediana de 302" in found[0]["texto"] and "não dá para saber" not in found[0]["texto"]
    assert not learn.compare_lessons(videos[:6])  # DMC5 com 2 vídeos: nenhuma lição
    mixed = [made(n, "Onimusha", 40, 300) for n in range(3)] + [made(n, "DMC5", 65, 100) for n in range(3)]
    texts = [l["texto"] for l in learn.compare_lessons(mixed)]
    assert len(texts) == 2 and all("não dá para saber" in t for t in texts)


def test_teste_do_canal_responde_ou_espera():
    test = learn.new_test("DMC5 funciona no canal?", True, "jogo", "dmc5")
    assert "4 Shorts com dmc5" in learn.advice(test) and learn.load_tests()[0]["pergunta"] == "DMC5 funciona no canal?"
    today = test["desde"]
    others = [made(n, "Onimusha", 40, 300, day="2026-01-01") for n in range(5)]
    old_dmc = [made(9, "DMC5", 40, 5, day="2026-01-01")]  # antes do teste: não conta
    waiting = learn.test_result(test, others + old_dmc + [made(n, "DMC5", 40, 100, day=today) for n in range(3)])
    assert "Ainda não dá para saber: 3 de 4" in waiting["resposta"] and len(waiting["videos"]) == 3
    done = learn.test_result(test, others + old_dmc + [made(n, "DMC5", 40, 100, day=today) for n in range(4)])
    assert done["resposta"].startswith("Não funcionou") and done["teste"] == 100 and done["outros"] == 300
    learn.drop_test(test["id"])
    assert learn.load_tests() == []
