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
