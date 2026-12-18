"""Canais que inspiram (#56): fora da curva comparado com o próprio canal, resumo curto e título copiado barrado."""
import json
import time

from fastapi.testclient import TestClient

from highlights import channel, references
from highlights.web import app as web
from highlights.web import logic

BIG = {"nome": "Grande", "arroba": "@grande", "videos": [], "shorts": [
    {"titulo": f"Boss {n} sem dano", "views": 100000, "segundos": 40} for n in range(6)] + [
    {"titulo": "O parry perfeito no Benkei", "views": 900000, "segundos": 35}]}
SMALL = {"nome": "Pequeno", "arroba": "@pequeno", "videos": [], "shorts": [
    {"titulo": f"Corte {n}", "views": 100, "segundos": 50} for n in range(5)] + [
    {"titulo": "Issen em câmera lenta", "views": 2000, "segundos": 28}]}


def test_fora_da_curva_e_do_proprio_canal():
    read = {"https://www.youtube.com/@grande": BIG, "https://www.youtube.com/@pequeno": SMALL}
    found = references.outliers(read, "9:16")
    assert [p["titulo"] for p in found] == ["Issen em câmera lenta", "O parry perfeito no Benkei"]  # 20× ganha de 9×
    assert found[0]["vezes"] == 20.0 and not found[0]["serie"]
    assert references.outliers(read, "16:9") == []
    text = references.prompt(read, "9:16")
    assert "Issen em câmera lenta" in text and "Nunca copie" in text and len(text.split()) < 400
    assert references.prompt({}, "9:16") == ""
    assert references.medians(read) == ["@grande: mediana de Shorts 100.000 views", "@pequeno: mediana de Shorts 100 views"]


def test_serie_e_titulo_parecido():
    posts = [{"titulo": f"Benkei parte {n}: sem dano", "views": 50 if n < 4 else 900} for n in range(6)]
    found = references.outliers({"u": {"nome": "X", "shorts": posts}}, "9:16")
    assert found and all(p["serie"] for p in found)
    read = {"u": BIG}
    assert references.too_close("O parry perfeito no Benkei!", read) == "O parry perfeito no Benkei"
    assert references.too_close("Benkei caiu na 4ª tentativa", read) == ""


def test_le_uma_vez_por_dia_e_canal_fora_do_ar_nao_trava():
    calls = []

    def reader(url):
        calls.append(url)
        if "fora" in url:
            raise RuntimeError("Não achei esse canal.")
        return BIG
    urls = references.handles("@grande, https://youtube.com/@fora, nome solto, @canal1, @canal2, @canal3, @canal4")
    assert len(urls) == 5 and urls[0] == "https://www.youtube.com/@grande"
    found = references.refresh(urls[:2], reader)
    assert list(found) == [urls[0]] and calls == urls[:2]
    references.refresh(urls[:2], reader)
    assert calls == urls[:2] + [urls[1]]  # o que leu hoje não lê de novo


def test_sem_canais_nada_muda_e_editar_guarda(monkeypatch):
    saved = channel.save_channel("Meu canal", "bosses")
    assert saved["inspira"] == "" and web._inspiration(saved, "9:16") == ("", [])
    monkeypatch.setattr(references, "refresh", lambda urls, reader=None, stats=None: {})
    client = TestClient(web.app)
    client.post("/canais", data={"canal_id": saved["id"], "canal_quem": "Meu canal", "canal_sobre": "bosses",
                                 "canal_inspira": "@grande"})
    assert channel.get_channel(saved["id"])["inspira"] == "@grande"
    references.FILE.write_text(json.dumps({"https://www.youtube.com/@grande": {**BIG, "lido_em": time.time()}}))
    text, names = web._inspiration(channel.get_channel(saved["id"]), "9:16")
    assert "O parry perfeito" in text and names == ["@grande"]
    box = client.get(f"/canais?canal={saved['id']}").text
    assert "Fazer algo assim" in box and "mediana de Shorts 100.000" in box
    again = channel.save_channel("Meu canal", "outra", saved["id"])  # salvar pelo caminho antigo, sem o campo, não apaga
    assert again["inspira"] == "@grande"


def test_titulo_copiado_nao_passa(tmp_path, monkeypatch):
    monkeypatch.setattr(logic, "OUTPUT_DIR", tmp_path)
    saved = channel.save_channel("Meu canal", "bosses", inspiring="@grande")
    references.FILE.write_text(json.dumps({"https://www.youtube.com/@grande": {**BIG, "lido_em": time.time()}}))
    live = tmp_path / "live"
    live.mkdir()
    (live / "project.json").write_text(json.dumps({"video_path": "x.mp4"}))

    def plan(folder, *a, **k):
        (folder / "ia-plan.json").write_text(json.dumps({"approved": [dict(id="a", start=0, end=9, accepted=True, reason="r",
                                                                         confidence=1, kind="luta", chapter="Benkei")],
                                                       "publication": {"titles": ["O parry perfeito no Benkei", "Benkei caiu"]}}))
        return type("P", (), {"items": [1], "usage": "", "summary": "", "script": {}})()
    monkeypatch.setattr("highlights.pipeline.plan_with_ai", plan)
    folder = web._make_cut(live, [], "", "", 30, {"aspect": "9:16", "canal": saved["id"]},
                           {"aspect": "9:16", "duration": 30, "shorts": {}, "chips": [], "sheet": {"inteiro": False}, "channel": ""})
    assert logic.load_review(folder)["publication"]["titles"] == ["Benkei caiu"]


def test_views_dos_shorts_pela_api_quando_a_leitura_nao_traz():
    no_views = {**SMALL, "shorts": [{**p, "views": 0, "id": f"v{n}"} for n, p in enumerate(SMALL["shorts"])]}
    asked = []

    def stats(ids):
        asked.extend(ids)
        return {i: {"views": 100 if i != "v5" else 2000, "segundos": 30} for i in ids}
    found = references.refresh(["https://www.youtube.com/@pequeno"], lambda url: no_views, stats)
    shorts = found["https://www.youtube.com/@pequeno"]["shorts"]
    assert asked == [f"v{n}" for n in range(6)] and shorts[5]["views"] == 2000
    assert references.outliers(found, "9:16")[0]["titulo"] == "Issen em câmera lenta"
    assert references.medians({"u": no_views}) == []  # sem views: sem mediana inventada
