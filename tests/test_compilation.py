"""Vídeo com várias lives (#57): agrupa por boss, escolhe a melhor vitória e cada trecho corta da sua gravação."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from highlights import compilation, pipeline
from highlights.ai.usage import Usage
from highlights.web import app as web
from highlights.web import logic

SITE = {"origin": "http://testserver"}


def make_live(root: Path, name: str, segments: list[dict]) -> Path:
    live = root / name
    live.mkdir(parents=True)
    video = live / "live.mp4"
    video.write_bytes(b"x" * 1000)
    (live / "project.json").write_text(json.dumps({"video_path": str(video), "duration": 100}))
    (live / "mapa.json").write_text(json.dumps({"segmentos": segments}))
    return live


@pytest.fixture()
def lives(tmp_path, monkeypatch):
    monkeypatch.setattr(logic, "OUTPUT_DIR", tmp_path)
    a = make_live(tmp_path, "2026-12-01_live", [
        {"start": 0, "end": 20, "descricao": "caminhada"},
        {"start": 20, "end": 80, "descricao": "cutscene do encontro com o boss Benkei"},
        {"start": 90, "end": 200, "descricao": "boss Benkei, 1ª tentativa, termina em morte"},
        {"start": 210, "end": 330, "descricao": "boss Benkei, 2ª tentativa, vitória"},
        {"start": 330, "end": 400, "descricao": "cutscene da vitória"}])
    b = make_live(tmp_path, "2026-12-02_live", [
        {"start": 10, "end": 100, "descricao": "boss monge de fogo vencido"},
        {"start": 500, "end": 560, "descricao": "boss Dohatsu, vitória"}])
    return a, b


class Grouper:
    def __init__(self, result):
        self.result = result

    def generate_plan(self, prompt, parts, schema=None, hint=""):
        self.text = parts[0].text
        return self.result, Usage(1, 1)


GROUPED = {"bosses": [
    {"nome": "Benkei", "ordem": 1, "encontro": ["1-1"], "vitoria": ["1-4"],
     "tentativas": [{"id": "1-2", "venceu": False}, {"id": "1-3", "venceu": True}]},
    {"nome": "Monge de fogo", "ordem": 2, "encontro": [], "vitoria": [], "tentativas": [{"id": "2-0", "venceu": True}]},
    {"nome": "Dohatsu", "ordem": 3, "encontro": ["9-9"], "vitoria": [], "tentativas": [{"id": "2-1", "venceu": True}]}]}


def test_acha_os_bosses_e_escolhe_a_melhor_vitoria(lives, tmp_path, monkeypatch):
    grouper = Grouper(GROUPED)
    monkeypatch.setattr(compilation, "get_provider", lambda settings: grouper)
    monkeypatch.setattr(compilation, "hits", lambda live, start, end: {210.0: 2, 10.0: 0, 500.0: None}[start])
    folder = compilation.prepare(list(lives), "Onimusha", tmp_path)
    assert "caminhada" not in grouper.text and "1-1" in grouper.text  # só o que pode ser de boss vai para a IA
    data = json.loads((folder / compilation.GROUPS).read_text())
    benkei = data["bosses"][0]
    assert benkei["escolhida"] == "1-3" and benkei["tentativas"][0]["golpes"] is None  # a derrota nem é medida
    assert [b["nome"] for b in data["bosses"]] == ["Benkei", "Monge de fogo", "Dohatsu"]
    named = {l.name: l for l in lives}
    chosen, spare = compilation.items(data, named)
    assert [(i["kind"], i["start"], i["end"]) for i in chosen[:3]] == [("encontro", 50, 80), ("boss", 210, 330), ("vitoria", 330, 350)]
    assert chosen[0]["transition"] == "fade_preto" and chosen[1]["transition"] == "corte"
    assert chosen[3]["source"].endswith("2026-12-02_live/live.mp4") and chosen[0]["source"].endswith("2026-12-01_live/live.mp4")
    assert spare == [] and len(chosen) == 5
    notes = compilation.check(list(lives), 600)
    assert any("GB" in n for n in notes)
    Path(chosen[3]["source"]).unlink()
    assert any("não está mais no PC" in n for n in compilation.check(list(lives), 600))
    assert all(i["chapter"] != "Monge de fogo" for i in compilation.items(data, named)[0])


def test_melhor_vitoria_menos_golpes_depois_mais_curta():
    found = [{"id": "a", "live": "x", "start": 0, "end": 100, "descricao": ""}, {"id": "b", "live": "x", "start": 200, "end": 250, "descricao": ""},
             {"id": "c", "live": "x", "start": 300, "end": 330, "descricao": ""}]
    boss = [{"nome": "B", "tentativas": [{"id": i, "venceu": True} for i in "abc"], "encontro": [], "vitoria": []}]
    golpes = {0: 1, 200: 1, 300: 4}
    assert compilation.choose(boss, found, lambda live, s, e: golpes[s])[0]["escolhida"] == "b"
    assert compilation.choose(boss, found, lambda live, s, e: None)[0]["escolhida"] == "c"  # sem barra: a mais curta


def test_cada_trecho_corta_da_sua_gravacao(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr("highlights.export.ffmpeg.export_cuts", lambda video, cuts, out, *a, **k: calls.append(
        (str(video), len(cuts), k.get("fps"))) or [Path(out) / f"{len(calls)}.mp4"])
    monkeypatch.setattr("highlights.export.transitions.join_with_transitions", lambda clips, t, out: out)
    monkeypatch.setattr("highlights.export.effects.source_info", lambda video: ("60000/1001", True))
    (tmp_path / "project.json").write_text(json.dumps({"video_path": "a.mp4"}))
    row = lambda s, src="": {"start": s, "end": s + 5, "source": src, "transition": "corte"}
    pipeline.export_plan(tmp_path, [row(0), row(10, "b.mp4"), row(20, "b.mp4"), row(30, "a.mp4")], "16:9", titles=False)
    assert calls == [("a.mp4", 1, "60"), ("b.mp4", 2, "60"), ("a.mp4", 1, "60")]
    calls.clear()
    pipeline.export_plan(tmp_path, [row(0), row(10)], "16:9", titles=False)
    assert calls == [("a.mp4", 2, "")]  # uma live só: como sempre


def test_telas_juntar_e_conferir(lives, tmp_path, monkeypatch):
    monkeypatch.setattr(compilation, "get_provider", lambda settings: Grouper(GROUPED))
    monkeypatch.setattr(compilation, "hits", lambda live, start, end: 0)
    for live in lives:
        (live / "ia-plan.json").write_text(json.dumps({"approved": []}))
    client = TestClient(web.app)
    assert "Juntar várias lives" in client.get("/").text
    answer = client.post("/juntar", data={"live": [l.name for l in lives], "jogo": "Onimusha"}, headers=SITE,
                         follow_redirects=False)
    from tests.test_youtube import finish
    page = finish(client, answer)
    assert "Os bosses dessas lives" in page and "Benkei" in page and "GB" in page
    name = next(tmp_path.glob("varias-lives-*")).name
    pub = Grouper({"titles": ["Onimusha: todos os bosses sem tomar dano"], "description": "Todos.", "hashtags": ["#x"]})
    monkeypatch.setattr(compilation, "get_provider", lambda settings: pub)
    monkeypatch.setattr(compilation, "proven", lambda data, chosen, lives: set())
    answer = client.post(f"/juntar/{name}", headers=SITE, follow_redirects=False, data={
        "nome-0": "Benkei", "incluir-0": "on", "tentativa-0": "1-3", "nome-1": "Dohatsu", "incluir-1": "on",
        "nome-2": "Dohatsu", "incluir-2": "on"})  # o mesmo boss com dois nomes vira um só
    finish(client, answer)
    review = logic.load_review(tmp_path / name)
    kept = logic.kept_items(review)
    assert [i["chapter"] for i in kept if i["kind"] == "boss"] == ["Benkei", "Dohatsu"]
    assert all(i["source"] for i in review["items"]) and review["publication"]["titles"] == ["Onimusha: todos os bosses"]
