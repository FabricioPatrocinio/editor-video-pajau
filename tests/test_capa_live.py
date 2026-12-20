"""Capa de live de zeramento (#34): três capas com a série, sem IA no teste."""
import json
import subprocess

from fastapi.testclient import TestClient

from highlights.export import series
from highlights.web import app as web, logic


def _live(tmp_path):
    video = tmp_path / "live.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=10", "-t", "40", "-vf", "hue=h=t*35:s=1+mod(t\\,3)",
                    str(video)], check=True)
    return video


def test_capa_de_live_faz_tres_com_a_serie_e_lembra_a_parte(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PAJAU_CAPA_IA", "false")
    monkeypatch.setattr(logic, "OUTPUT_DIR", tmp_path / "output")
    video = _live(tmp_path)
    client = TestClient(web.app)
    page = client.post("/capa-live", data={"caminho": str(video), "jogo": "Onimusha: Way of the Sword", "parte": "3", "modo": "Carnificina",
                                           "japones": "on", "nome_japones": "鬼武者"}).text
    assert "/capa-live/onimusha-way-of-the-sword-parte-3/capa" in page and page.count("<img") >= 4
    data = json.loads((tmp_path / "output/capas-de-live/onimusha-way-of-the-sword-parte-3/capas/capas.json").read_text())
    assert [c["text"] for c in data["covers"]] == ["ZERANDO *ONIMUSHA*"] * 3
    assert data["serie"]["etiqueta"] == "PART 3" and data["serie"]["japones"] == "鬼武者" and data["serie"]["modo"] == "Carnificina"
    assert len({c["color"] for c in data["covers"]}) == 3  # cada opção com uma cor
    # Trocar a cor redesenha com a série; a tela já abre na próxima parte, com o japonês guardado.
    assert client.post("/capa-live/onimusha-way-of-the-sword-parte-3/capa", data={"n": "2", "cor": "rosa"}).status_code == 200
    assert json.loads((tmp_path / "output/capas-de-live/onimusha-way-of-the-sword-parte-3/capas/capas.json").read_text()
                      )["covers"][1]["color"] == "rosa"
    home = client.get("/capa-live").text
    assert 'value="4"' in home and "鬼武者" in home and "Carnificina" in home
    assert client.get("/capa-live/japones", params={"jogo": "onimusha: way of the sword"}).text == "鬼武者"
    assert client.get("/capa-live/..%2F..%2Fetc/arquivo/passwd").status_code == 404


def test_capa_de_live_sem_video_explica():
    page = TestClient(web.app).post("/capa-live", data={"caminho": "", "jogo": "X", "parte": "1"}).text
    assert "Escolha o vídeo da live" in page


def test_nome_curto_e_pasta():
    assert series.short_name("Onimusha: Way of the Sword") == "Onimusha"
    assert series.short_name("Elden Ring - Nightreign") == "Elden Ring"
    assert series.slug("Ōkami HD", 2) == "okami-hd-parte-2"


def test_estilo_da_serie_vale_para_a_proxima_parte_e_aparece_o_historico(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PAJAU_CAPA_IA", "false")
    monkeypatch.setattr(logic, "OUTPUT_DIR", tmp_path / "output")
    video = _live(tmp_path)
    client = TestClient(web.app)
    form = {"caminho": str(video), "jogo": "Onimusha", "parte": "1"}
    client.post("/capa-live", data=form)
    client.post("/capa-live/onimusha-parte-1/capa", data={"n": "2", "fonte": "bangers"})
    client.post("/capa-live/onimusha-parte-1/capa", data={"n": "2", "cor": "verde"})
    assert series.remembered("Onimusha")["estilo"] == {"font": "bangers", "color": "verde"}
    page = client.post("/capa-live", data={**form, "parte": "2"}).text
    data = json.loads((tmp_path / "output/capas-de-live/onimusha-parte-2/capas/capas.json").read_text())
    assert {(c["font"], c["color"]) for c in data["covers"]} == {("bangers", "verde")}  # as 3 no estilo da série
    assert "Part 1" in page and "Part 2" in page and "/capa-live/onimusha-parte-1" in page
    old = client.get("/capa-live/onimusha-parte-1").text
    assert "/capa-live/onimusha-parte-1/capa" in old and "Part 2" in old


def test_outra_chamada_vira_outra_serie_do_mesmo_jogo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PAJAU_CAPA_IA", "false")
    monkeypatch.setattr(logic, "OUTPUT_DIR", tmp_path / "output")
    video = _live(tmp_path)
    client = TestClient(web.app)
    client.post("/capa-live", data={"caminho": str(video), "jogo": "Devil May Cry 5", "parte": "1",
                                    "japones": "on", "nome_japones": "デビル メイ クライ 5"})
    page = client.post("/capa-live", data={"caminho": str(video), "jogo": "Devil May Cry 5", "parte": "1", "modo": "Vergil",
                                           "chamada": "Bloody Palace", "ingles": "Bloody Palace run", "japones": "on"}).text
    data = json.loads((tmp_path / "output/capas-de-live/devil-may-cry-5-bloody-palace-parte-1/capas/capas.json").read_text())
    assert [c["text"] for c in data["covers"]] == ["BLOODY PALACE *DEVIL MAY CRY 5*"] * 3
    assert data["serie"]["ingles"] == "BLOODY PALACE RUN" and data["serie"]["japones"] == "デビル メイ クライ 5"
    assert "Devil May Cry 5 · Bloody Palace" in page  # o histórico só mostra as partes desta série
    assert [p["parte"] for p in series.parts(tmp_path / "output", "Devil May Cry 5")] == [1]
    assert series.remembered("Devil May Cry 5")["chamada"] == "Zerando"
    home = client.get("/capa-live").text  # a tela abre na série usada por último
    assert 'value="Bloody Palace"' in home and 'value="BLOODY PALACE RUN"' in home and 'value="2"' in home
