"""Título, descrição e capa na live sozinhos, com um YouTube de mentira: nenhum teste usa a internet."""
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from highlights import live, youtube
from highlights.web import app as web

KEY = json.dumps({"installed": {"client_id": "id", "client_secret": "segredo"}})
EDIT = f"{youtube.SCOPES} {youtube.PLAYLISTS}"


def connect(scope=EDIT):
    youtube.save_key(KEY)
    data = youtube._load()
    data["contas"]["UC1"] = {"nome": "Canal", "arroba": "@canal", "acesso": "a", "renovar": "r", "vence": time.time() + 999,
                             "escopo": scope}
    youtube._save(data)
    youtube.set_options("", conta="UC1")


def google(seen, live_after=0):
    """Um YouTube que só mostra a live depois de `live_after` consultas (ela demora a aparecer quando o OBS começa)."""
    asked = {"lives": 0}

    def handler(request):
        path = request.url.path.rsplit("/", 1)[-1]
        seen.append((request.method, path, dict(request.url.params), request.content))
        if path == "liveBroadcasts":
            asked["lives"] += request.url.params["broadcastStatus"] == "active"
            show = asked["lives"] > live_after and request.url.params["broadcastStatus"] == "active"
            return httpx.Response(200, json={"items": [{"id": "LIVE1", "snippet": {"title": "Live de Pajau",
                                                                                   "actualStartTime": "2026-12-20T20:00:00Z"}}]
                                             if show else []})
        if path == "videos" and request.method == "GET":
            return httpx.Response(200, json={"items": [{"snippet": {"title": "Live de Pajau", "categoryId": "20",
                                                                    "tags": ["dmc5"], "defaultAudioLanguage": "pt-BR"}}]})
        return httpx.Response(200, json={})

    return lambda: httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def cover(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "capa.jpg"
    Image.new("RGB", (1280, 720), "red").save(path)
    return path


def test_pacote_vai_para_a_live_quando_ela_aparece_e_so_uma_vez(cover):
    connect()
    live.prepare("Bloody Palace com VERGIL | Parte 1", "Descrição <com> sinais", cover, "")
    seen, waits = [], []
    text = live.apply(wait=60, pause=5, client=google(seen, live_after=2), sleep=waits.append)
    assert "LIVE1" in text and waits == [5, 5]  # esperou a live aparecer
    put = next(json.loads(body) for method, path, _, body in seen if method == "PUT")
    assert put == {"id": "LIVE1", "snippet": {"title": "Bloody Palace com VERGIL | Parte 1", "description": "Descrição ‹com› sinais",
                                              "categoryId": "20", "tags": ["dmc5"], "defaultAudioLanguage": "pt-BR"}}
    assert any(path == "set" and params["videoId"] == "LIVE1" for _, path, params, _ in seen)  # a capa
    assert live.load()["aplicado"]["id"] == "LIVE1"
    assert live.apply(client=google([])) == "Nenhum pacote de live esperando."  # a próxima live não leva o mesmo pacote


def test_sem_live_no_ar_o_pacote_continua_guardado(cover):
    connect()
    live.prepare("Título", "", None, "")
    text = live.apply(wait=0, client=google([], live_after=99), sleep=lambda s: None)
    assert "Não achei a live" in text and live.pending()


def test_sem_permissao_de_editar_explica(cover):
    connect(scope=youtube.SCOPES)
    live.prepare("Título", "", None, "")
    with pytest.raises(RuntimeError, match="permissão de editar"):
        live.apply(wait=0, client=google([]), sleep=lambda s: None)
    assert live.pending()


def test_login_da_live_pede_a_permissao_de_editar_e_a_tela_mostra(cover):
    connect(scope=youtube.SCOPES)
    youtube.set_options("", live=True)
    url = youtube.login_url("", "/capa-live", "http://127.0.0.1:7860/youtube/voltar")
    assert youtube.PLAYLISTS in httpx.URL(url).params["scope"].split()
    page = TestClient(web.app).get("/capa-live").text
    assert "Dar a permissão de editar a live" in page
    connect()
    live.prepare("Bloody Palace com VERGIL", "", None, "")
    page = TestClient(web.app).get("/capa-live").text
    assert "quando a live começar" in page and "Esperando a próxima live" in page and "Bloody Palace com VERGIL" in page


def studio(seen, live=False):
    """Um YouTube sem nenhuma live aberta (ninguém abriu o Studio): o Pajau cria e liga na chave padrão."""
    def handler(request):
        path = request.url.path.split("/youtube/v3/")[-1]
        seen.append((request.method, path, dict(request.url.params), request.content))
        if path == "liveBroadcasts" and request.method == "GET":
            return httpx.Response(200, json={"items": [{"id": "OLD", "snippet": {"title": "x"}}] if live else []})
        if path == "liveStreams":
            return httpx.Response(200, json={"items": [{"id": "OUTRA", "snippet": {"isDefaultStream": False}},
                                                       {"id": "PADRAO", "snippet": {"isDefaultStream": True}}]})
        if path == "liveBroadcasts" and request.method == "POST":
            return httpx.Response(200, json={"id": "NOVA"})
        if path == "videos" and request.method == "GET":
            return httpx.Response(200, json={"items": [{"snippet": {"title": "x", "categoryId": "20"}}]})
        return httpx.Response(200, json={})
    return lambda: httpx.Client(transport=httpx.MockTransport(handler))


def test_sem_studio_o_pajau_cria_a_live_ligada_na_chave_do_obs(cover):
    connect()
    live.prepare("DMC5 com VERGIL | Parte 1", "Descrição", cover, "")
    seen = []
    text = live.start(client=studio(seen))
    assert "https://youtu.be/NOVA" in text
    insert = next(json.loads(body) for method, path, _, body in seen if method == "POST" and path == "liveBroadcasts")
    assert insert["snippet"]["title"] == "DMC5 com VERGIL | Parte 1" and insert["status"]["privacyStatus"] == "public"
    assert insert["contentDetails"]["enableAutoStart"] is True and insert["status"]["selfDeclaredMadeForKids"] is False
    bind = next(params for method, path, params, _ in seen if path == "liveBroadcasts/bind")
    assert bind["id"] == "NOVA" and bind["streamId"] == "PADRAO"
    assert any(path == "thumbnails/set" and params["videoId"] == "NOVA" for _, path, params, _ in seen)
    assert live.load()["aplicado"]["id"] == "NOVA" and not live.pending()
    assert "OLD" in live.start(client=studio([], live=True))  # a próxima usa a que já existe, sem criar outra


def test_criar_live_sem_permissao_explica(cover):
    connect(scope=youtube.SCOPES)
    live.prepare("Título", "", None, "")
    with pytest.raises(RuntimeError, match="permissão de editar"):
        live.start(client=studio([]))


def test_live_entra_na_playlist_da_serie_e_cria_se_nao_existir(cover):
    connect()
    live.prepare("DMC5 com VERGIL | Parte 1", "", cover, "", playlist="DMC5 com Vergil: zerando do zero")
    seen = []
    base = studio(seen)

    def handler(request):
        path = request.url.path.split("/youtube/v3/")[-1]
        if path == "playlists" and request.method == "POST":
            seen.append(("POST", path, {}, request.content))
            return httpx.Response(200, json={"id": "PL1"})
        if path == "playlists":
            return httpx.Response(200, json={"items": []})
        if path == "playlistItems":
            seen.append(("POST", path, {}, request.content))
            return httpx.Response(200, json={})
        return base().send(request)
    text = live.start(client=lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    created = next(json.loads(b) for m, p, _, b in seen if p == "playlists")
    item = next(json.loads(b) for m, p, _, b in seen if p == "playlistItems")
    assert created["snippet"]["title"] == "DMC5 com Vergil: zerando do zero" and created["status"]["privacyStatus"] == "public"
    assert item["snippet"] == {"playlistId": "PL1", "resourceId": {"kind": "youtube#video", "videoId": "NOVA"}}
    assert live.load()["aplicado"]["playlist"] == "ok" and "Playlist: ok" in text


def test_playlist_falhando_nao_estraga_a_live(cover):
    connect()
    live.prepare("Título", "", None, "", playlist="Série")
    base = studio([])

    def handler(request):
        if "playlist" in request.url.path:
            return httpx.Response(403, json={"error": {"message": "sem cota"}})
        return base().send(request)
    live.start(client=lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    done = live.load()["aplicado"]
    assert done["id"] == "NOVA" and done["playlist"] and done["playlist"] != "ok"
