"""Ligar cada Short ao vídeo completo (#54), com um YouTube de mentira."""
import json
from datetime import date, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from highlights import learn, links, youtube
from highlights.web import app as web
from highlights.web import logic
from tests.test_youtube import connect, fake

SITE = {"origin": "http://testserver"}


@pytest.fixture()
def output(tmp_path, monkeypatch):
    monkeypatch.setattr(logic, "OUTPUT_DIR", tmp_path)
    return tmp_path


def cut(output, live, number, aspect, clips, game="Onimusha", **sent):
    folder = output / live / "cortes" / number
    folder.mkdir(parents=True)
    items = [{"start": a, "end": b, "title": "Luta"} for a, b in clips]
    for place in (folder, output / live):
        (place / "project.json").write_text(json.dumps({"source": "live.mp4", "duration": 999}))
        (place / "ia-plan.json").write_text(json.dumps({"approved": items}))
    (folder / "revisao.json").write_text(json.dumps({"aspect": aspect, "items": items, "kept": list(range(len(items)))}))
    (folder / "v.mp4").write_bytes(b"x")
    (folder / "pedido.json").write_text(json.dumps({"jogo": game, "aspect": aspect, "canal": ""}))
    (folder / "resultado.json").write_text(json.dumps({"video": str(folder / "v.mp4"), "youtube": {
        "id": f"{live}-{number}", "titulo": f"Título {live} {number}", "studio": "https://studio.youtube.com/x",
        "visibilidade": "publico", "agendado": "", **sent}}))
    return folder


def entry(id, short, clips, live="a", game="onimusha", day=1, no_ar=True, canal="", privado=False, **link):
    return {"pasta": id, "id": id, "titulo": id, "studio": "", "ligacao": link, "short": short, "live": live, "jogo": game,
            "canal": canal, "trechos": clips, "quando": datetime(2026, 12, day).astimezone(), "no_ar": no_ar, "privado": privado}


def test_escolhe_a_mesma_luta_depois_o_mais_novo_do_jogo():
    short = entry("s", True, [(100, 130)])
    same, near = entry("luta", False, [(90, 200)]), entry("live", False, [(500, 900)], day=5)
    newer, other = entry("novo", False, [(100, 130)], live="b", day=9), entry("outro", False, [(1, 2)], live="c", game="dmc", day=10)
    foreign, hidden = entry("canal", False, [(100, 130)], canal="x"), entry("privado", False, [(100, 130)], privado=True)
    everyone = [short, newer, other, near, foreign, hidden, same]
    assert [o["id"] for o in links.options(short, everyone)] == ["luta", "live", "novo"]
    assert links.status(short, everyone)["estado"] == "falta"
    assert links.status(short, [short, other, foreign, hidden])["estado"] == "sem_longo"
    assert links.status(short, [short, {**same, "no_ar": False}])["estado"] == "esperando"
    late = entry("agendado", False, [], live="d", day=20, no_ar=False)
    assert links.options(short, [late, newer])[0]["id"] == "novo"  # do mesmo jogo, o que já dá para ligar vem antes
    nameless = {**short, "jogo": ""}
    assert links.options(nameless, [{**newer, "jogo": ""}]) == []


def test_lembra_ate_marcar_e_o_longo_que_sai_depois_cria_o_lembrete(output):
    short = cut(output, "a", "01", "9:16", [(100, 130)])
    client = TestClient(web.app)
    assert "ainda sem caminho" not in client.get("/videos").text
    assert "Ainda não há vídeo longo" in client.get("/pronto/a--01").text
    cut(output, "a", "02", "16:9", [(90, 300)])
    cut(output, "b", "01", "16:9", [(1, 9)], game="ONIMUSHA")
    text = client.get("/videos").text
    assert "1 Short(s) ainda sem caminho" in text and 'data-copy="Título a 02"' in text
    done = client.get("/pronto/a--01").text
    assert "Falta 1 passo" in done and "tem a mesma luta" in done and "Título b 01" in done
    assert "Caminho até o vídeo" not in client.get("/pronto/a--02").text  # o longo não precisa de ligação

    def mark(**data):
        return client.post("/videos/a--01/ligar", data=data, headers=SITE, follow_redirects=False)
    assert client.post("/videos/a--01/ligar", data={"longo": "a-02"}, headers={"origin": "http://mau"}).status_code == 403
    assert mark(longo="b-01", voltar="pronto").headers["location"].startswith("/pronto/a--01")
    assert 'data-copy="Título b 01"' in client.get("/videos").text
    mark(longo="nenhum", feito="on")
    assert youtube.sent(short)["ligacao"] == {"longo": "nenhum", "feito": ""}
    assert "ainda sem caminho" not in client.get("/videos").text
    mark(longo="a-02", feito="on")
    assert "Ligado ao vídeo completo" in client.get("/videos").text
    assert list(links.linked(web._link_entries())) == ["a-02"]


def test_longo_agendado_espera_a_estreia(output):
    cut(output, "a", "01", "9:16", [(100, 130)])
    cut(output, "a", "02", "16:9", [(90, 300)], agendado=(datetime.now().astimezone() + timedelta(days=2)).isoformat())
    client = TestClient(web.app)
    assert "ainda vai estrear" in client.get("/pronto/a--01").text
    assert "ainda sem caminho" not in client.get("/videos").text


def test_permissao_de_playlist_so_para_quem_liga():
    connect()
    assert youtube.PLAYLISTS not in youtube.login_url("", "/", "http://x").replace("%3A", ":").replace("%2F", "/").replace("+", " ").split("scope=")[1].split("&")[0].split()
    youtube.set_options("", playlist=True)
    assert "auth%2Fyoutube&" in youtube.login_url("", "/", "http://x") + "&"
    assert not youtube.edits_playlists("")


def test_playlist_do_jogo_acha_cria_e_lembra():
    connect()
    calls, lists = [], [{"id": "P0", "snippet": {"title": "Outro"}}]

    def api(request):
        calls.append((request.method, request.url.path.rsplit("/", 1)[-1]))
        if request.method == "GET":
            return httpx.Response(200, json={"items": lists})
        body = json.loads(request.content)
        if request.url.path.endswith("/playlists"):
            lists.append({"id": f"P{len(lists)}", "snippet": body["snippet"]})
            return httpx.Response(200, json=lists[-1])
        known = body["snippet"]["playlistId"] in [p["id"] for p in lists]
        return httpx.Response(200 if known else 404, json={})

    youtube.add_to_playlist("v1", "Onimusha", "", fake(api))
    assert calls == [("GET", "playlists"), ("POST", "playlists"), ("POST", "playlistItems")]
    calls.clear()
    youtube.add_to_playlist("v2", "ONIMUSHA", "", fake(api))
    assert calls == [("POST", "playlistItems")]
    lists.pop()  # a pessoa apagou a playlist no YouTube
    calls.clear()
    youtube.add_to_playlist("v3", "Onimusha", "", fake(api))
    assert calls[0] == ("POST", "playlistItems") and len(calls) == 4


def test_playlist_que_falha_nao_atrapalha_a_publicacao(output, monkeypatch):
    long = cut(output, "a", "02", "16:9", [(90, 300)])
    tries = []

    def broken(*_):
        tries.append(1)
        raise RuntimeError("cota")
    monkeypatch.setattr(youtube, "add_to_playlist", broken)
    connect()
    web._into_playlist(long, "16:9")
    youtube.set_options("", playlist=True)
    web._into_playlist(long, "16:9")  # ligou a opção, mas não deu a permissão
    assert not tries
    monkeypatch.setattr(youtube, "edits_playlists", lambda channel: True)
    web._into_playlist(long, "9:16")
    assert not tries
    web._into_playlist(long, "16:9")
    assert tries and youtube.sent(long)["playlist"] == "cota" and youtube.sent(long)["id"] == "a-02"


def test_views_por_dia_antes_e_depois_de_ligar():
    connect()
    day = date.today() - timedelta(days=5)

    def api(views):
        rows = [[(day + timedelta(days=n)).isoformat(), v] for n, v in views.items()]
        return fake(lambda request: httpx.Response(200, json={"columnHeaders": [{"name": "day"}, {"name": "views"}], "rows": rows}))
    when = f"{day}T12:00:00-03:00"
    assert learn.before_after("v", "", when, api({-2: 10, -1: 20, 0: 999, 1: 30, 2: 50})) == {
        "antes": 15.0, "depois": 40.0, "dias_antes": 2, "dias_depois": 2}
    assert learn.before_after("v", "", when, api({-2: 10, -1: 20, 0: 5})) == {}
    assert learn.before_after("v", "", when, api({})) == {}
