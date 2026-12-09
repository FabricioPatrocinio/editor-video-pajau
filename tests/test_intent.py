"""A ficha do pedido: o que a pessoa escreve vale mais do que o que está marcado na tela."""
import time

from fastapi.testclient import TestClient

from highlights.ai import intent
from highlights.ai.usage import Usage
from highlights.export.transitions import only_allowed
from highlights.web import app as web
from highlights.web import jobs


def sheet(**values):
    return intent.clean(values)


def test_texto_vence_a_tela():
    aspect, seconds, count, changes = intent.resolve(sheet(duracao_segundos=840), "16:9", 600, 1)
    assert (aspect, seconds, count) == ("16:9", 840, 1) and "14 min" in changes[0] and "10 min" in changes[0]
    # Pediu Short com a tela em vídeo: muda o formato e usa a duração normal de Short, não os 10 min.
    assert intent.resolve(sheet(formato="9:16"), "16:9", 600, 1)[:2] == ("9:16", 45)
    assert intent.resolve(sheet(quantidade=3), "9:16", 45, 1)[2] == 3
    assert intent.resolve(sheet(duracao_segundos=840), "9:16", 45, 1)[1] == 180  # limite do Short, e avisa
    assert intent.resolve(sheet(duracao_segundos=600, quantidade=1), "16:9", 600, 1)[3] == []  # nada mudou: não pergunta
    assert intent.resolve(sheet(), "9:16", 30, 2) == ("9:16", 30.0, 2, [])


def test_resposta_torta_vira_nao_disse():
    result = sheet(formato="quadrado", duracao_segundos="dez", proibir=["morte", "voar"], transicoes="corte", legenda="talvez")
    assert result == {**intent.EMPTY, "proibir": ["morte"]}


def test_leitura_por_palavras_soma_e_falha_nao_para(monkeypatch):
    class Fake:
        def generate_plan(self, *a):
            return {"duracao_segundos": 840, "proibir": []}, Usage()
    monkeypatch.setattr(intent, "get_provider", lambda settings: Fake())
    monkeypatch.setattr(intent.usage_ledger, "record", lambda usage: None)
    result, _ = intent.read_request("vídeo de 14 minutos, sem tomar dano")
    assert result["proibir"] == ["golpe sofrido"] and result["duracao_segundos"] == 840
    monkeypatch.setattr(intent, "get_provider", lambda settings: 1 / 0)
    result, _ = intent.read_request("sem mortes")
    assert result["proibir"] == ["morte"] and "aviso" in result
    assert intent.read_request("", "", "") == (intent.clean({}), "")


def test_proibicoes_do_texto_vao_para_o_ignorar_sem_repetir():
    text = intent.full_avoid("minhas mortes", sheet(proibir=["morte", "golpe sofrido"], proibir_outros=["chat"]))
    assert text == "minhas mortes; chat; golpes sofridos pelo jogador"


def test_so_as_transicoes_pedidas():
    items = [{"transition": t} for t in ("corte", "flash", "zoom", "corte")]
    assert [i["transition"] for i in only_allowed(items, ["corte"])] == ["corte"] * 4
    assert [i["transition"] for i in only_allowed(items, ["flash", "chicote"])][1:] == ["flash", "flash", "chicote"]


def test_pergunta_antes_de_gastar_e_respeita_a_correcao(tmp_path, monkeypatch):
    video = tmp_path / "live.mp4"
    video.write_bytes(b"x")
    monkeypatch.setattr("highlights.ai.config.check_ai_ready", lambda *a: "")
    monkeypatch.setattr(web, "save_settings", lambda s: s)
    monkeypatch.setattr(intent, "read_request", lambda *a: (
        sheet(duracao_segundos=840, proibir=["morte"], proibir_outros=["chat"], transicoes=["corte"]), ""))
    monkeypatch.setattr("highlights.download.youtube.probe_video", lambda path: {"duration": 4000})
    started = []
    monkeypatch.setattr(web, "_start_analysis", lambda draft: started.append(draft) or "/progresso/x")
    client = TestClient(web.app)

    def ask(duration):
        answer = client.post("/analisar", data={"caminho": str(video), "formato": "16:9", "duracao": duration,
                                                "pedido": "14 minutos sem mortes"}, follow_redirects=False)
        job = jobs.JOBS[answer.headers["location"].rsplit("/", 1)[1]]
        while not (job.done or job.error):
            time.sleep(0.02)
        assert not job.error, job.error
        return job.result_url

    url = ask("10")
    page = client.get(url).text
    assert url.startswith("/entendi/") and not started and "14 min" in page and 'value="14"' in page
    client.post(url.replace("entendi", "comecar"), follow_redirects=False,
                data={"formato": "16:9", "duracao": "12", "proibir_outros": "chat", "fim": "o boss caindo"})
    draft = started.pop()
    assert draft["seconds"] == 720 and draft["sheet"]["proibir"] == [] and draft["sheet"]["proibir_outros"] == ["chat"]
    assert draft["sheet"]["fim"] == "o boss caindo" and draft["sheet"]["transicoes"] == []
    assert ask("14") == "/progresso/x" and started  # o campo já dizia 14: começa direto


def test_sem_cortes_no_meio_usa_a_duracao_do_video():
    whole = sheet(inteiro=True)
    aspect, seconds, count, changes = intent.resolve(whole, "9:16", 90, 3, length=142)
    assert (aspect, seconds, count) == ("9:16", 142, 1) and "só aparo" in changes[0]
    assert intent.resolve(whole, "9:16", 90, 1, length=248)[1] == 180      # limite do Short
    assert intent.resolve(whole, "16:9", 600, 1, 248, whole=True)[3] == []  # já estava ligado na tela: não pergunta
    assert "UM único trecho" in intent.for_planner(whole)


def test_plano_sem_cortes_vira_um_trecho_so(tmp_path, monkeypatch):
    import json
    from highlights import pipeline
    from highlights.ai.plan import Candidate, PlanItem, ReviewPlan
    (tmp_path / "project.json").write_text(json.dumps({"video_path": "x.mp4"}))
    item = lambda a, b: PlanItem("a", a, b, True, "x", 1.0, "luta", "flash")
    monkeypatch.setattr(pipeline, "build_review_plan", lambda *a, **k: ReviewPlan(
        [item(0, 7), item(15, 141)], [], "", "t", "", reserves=[item(8, 12)]))
    monkeypatch.setattr(pipeline, "log_run", lambda *a, **k: None)
    plan = pipeline.plan_with_ai(tmp_path, [Candidate("a", 0.0, 248.0, 1.0, [])], "corta o final", "", 180, "9:16",
                                 sheet=sheet(inteiro=True, proibir=["morte"]))
    assert [(i.start, i.end, i.transition) for i in plan.items] == [(0, 141, "corte")] and not plan.reserves
    assert "sem cortes no meio" in plan.warnings[0]


def test_frase_com_duas_leituras_vira_pergunta(tmp_path, monkeypatch):
    assert intent.clean({"duvida": "Quer as chegadas?", "duvida_opcoes": ["Sim"]})["duvida"] == ""  # sem as 2 respostas
    video = tmp_path / "live.mp4"
    video.write_bytes(b"x")
    monkeypatch.setattr("highlights.ai.config.check_ai_ready", lambda *a: "")
    monkeypatch.setattr(web, "save_settings", lambda s: s)
    options = ["Quero as chegadas e a cinemática", "Não quero chegadas nem cinemática"]
    monkeypatch.setattr(intent, "read_request", lambda *a: (
        intent.clean({"duvida": "Você quer as chegadas e a cinemática?", "duvida_opcoes": options}), ""))
    monkeypatch.setattr("highlights.download.youtube.probe_video", lambda path: {"duration": 4000})
    started = []
    monkeypatch.setattr(web, "_start_analysis", lambda draft: started.append(draft) or "/progresso/x")
    client = TestClient(web.app)
    answer = client.post("/analisar", data={"caminho": str(video), "formato": "16:9", "duracao": "10",
                                            "pedido": "quero algo bem montado"}, follow_redirects=False)
    job = jobs.JOBS[answer.headers["location"].rsplit("/", 1)[1]]
    while not (job.done or job.error):
        time.sleep(0.02)
    assert job.result_url.startswith("/entendi/") and not started  # nada mudou na tela, mas pergunta antes de gastar
    assert "Você quer as chegadas e a cinemática?" in client.get(job.result_url).text
    client.post(job.result_url.replace("entendi", "comecar"), follow_redirects=False,
                data={"formato": "16:9", "duracao": "10", "duvida": options[0]})
    assert started.pop()["request"].endswith("(Esclarecendo: Quero as chegadas e a cinemática.)")
