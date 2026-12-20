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
