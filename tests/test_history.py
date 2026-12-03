import json
import time

from fastapi.testclient import TestClient

from highlights.web import app as web
from highlights.web import history, jobs, logic


def test_pedido_fica_guardado_palavra_por_palavra_mesmo_se_falhar(tmp_path, monkeypatch):
    monkeypatch.setattr(logic, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setattr(web, "save_settings", lambda s: s)
    text = "Corta só o final,  mas deixa a \"entrada\" <b>inteira</b>\nporque é engraçado"
    client = TestClient(web.app)
    answer = client.post("/analisar", data={"caminho": "/nao/existe.mp4", "pedido": text, "formato": "9:16", "duracao": "90",
                                            "inteiro": "on", "jogo": "MW2"}, follow_redirects=False)
    job = jobs.JOBS[answer.headers["location"].rsplit("/", 1)[1]]
    while not (job.done or job.error):
        time.sleep(0.02)
    assert job.error
    saved = history.past_requests(tmp_path / "output")[0]
    assert saved["pedido"] == text and saved["inteiro"] == "on" and saved["caminho"] == "/nao/existe.mp4"
    page = client.get("/?repetir=1").text
    assert 'data-repetir="1"' in page and "<b>inteira</b>" not in page and "&lt;b&gt;inteira" in page


def test_lista_sem_repetidos_com_os_videos_antigos(tmp_path):
    folder = tmp_path / "output" / "live" / "cortes" / "01"
    folder.mkdir(parents=True)
    (folder / "pedido.json").write_text(json.dumps({"pedido": "pedido antigo", "aspect": "16:9", "duracao": 10.0,
                                                    "quando": "2026-01-01T10:00"}))
    for text in ("só bosses", "outro", "Só  bosses", "   "):
        history.save_request({"pedido": text})
    found = history.past_requests(tmp_path / "output")
    assert sorted(r["pedido"] for r in found) == ["Só  bosses", "outro", "pedido antigo"]
    assert found[-1]["duracao"] == "10" and found[-1]["data"] == "01/01 10:00"
    assert logic.asked_text(folder) == "pedido antigo"
