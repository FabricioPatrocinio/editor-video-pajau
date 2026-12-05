"""TikTok: login de desktop, envio em pedaços e a tela, sempre com um TikTok de mentira."""
import hashlib
import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from highlights import tiktok, youtube
from highlights.web import app as web
from highlights.web import logic

MB = 1024 * 1024


def fake(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def connect():
    tiktok.save_key("chave-do-app", "segredo-do-app")
    tiktok._save({**tiktok._load(), "conta": {"nome": "Pajau TT", "acesso": "a", "vence": time.time() + 999, "renovar": "r"}})


def test_chave_errada_e_login_de_desktop():
    with pytest.raises(RuntimeError, match="Client key"):
        tiktok.save_key("abc", "")
    tiktok.save_key(" chave-do-app ", "segredo-do-app")
    url = tiktok.login_url("/pronto/live#tiktok", "http://127.0.0.1:7860/tiktok/voltar/")
    query = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert query["client_key"] == "chave-do-app" and query["scope"] == "user.info.basic,video.upload"
    verifier = tiktok._PENDING[query["state"]][0]
    assert query["code_challenge"] == hashlib.sha256(verifier.encode()).hexdigest()  # hexadecimal, como o TikTok pede
    sent = {}

    def api(request):
        if request.url.path.endswith("/oauth/token/"):
            sent.update(parse_qs(request.content.decode()))
            return httpx.Response(200, json={"access_token": "A", "expires_in": 86400, "refresh_token": "R",
                                             "refresh_expires_in": 31536000, "open_id": "o", "scope": "user.info.basic,video.upload"})
        return httpx.Response(200, json={"data": {"user": {"display_name": "Meu TikTok"}}})

    assert tiktok.finish_login("codigo", query["state"], fake(api)) == {"nome": "Meu TikTok"}
    assert sent["code_verifier"] == [verifier] and sent["client_secret"] == ["segredo-do-app"]
    assert tiktok.account() == {"nome": "Meu TikTok"}
    with pytest.raises(RuntimeError, match="expirou"):
        tiktok.finish_login("codigo", query["state"], fake(api))


def test_pedacos_seguem_a_regra_do_tiktok():
    assert tiktok.chunks(3 * MB) == (3 * MB, 1)
    assert tiktok.chunks(25 * MB) == (10 * MB, 2)  # o último leva o resto: 15 MB
    assert tiktok.chunks(10 * MB) == (10 * MB, 1)
    assert tiktok.caption("Dois monstros", ["#onimusha", "shorts", "#Shorts"]) == "Dois monstros #onimusha"
    long = tiktok.caption("🔥" * 1000 + " fim", ["#" + "a" * 300])
    assert len(long.encode("utf-16-le")) // 2 <= 2200 and long == "🔥" * 1000 + " fim"


def test_envia_em_pedacos_e_explica_o_limite(tmp_path):
    connect()
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x" * (25 * MB))
    ranges = []

    def api(request):
        if request.url.path.endswith("/inbox/video/init/"):
            body = json.loads(request.content)["source_info"]
            assert (body["chunk_size"], body["total_chunk_count"], body["video_size"]) == (10 * MB, 2, 25 * MB)
            return httpx.Response(200, json={"data": {"publish_id": "p1", "upload_url": "https://up.example/x?t=1"}})
        ranges.append((request.headers["content-range"], len(request.content)))
        return httpx.Response(201 if len(ranges) == 2 else 206)

    assert tiktok.send_draft(video, client=fake(api)) == "p1"
    assert ranges == [(f"bytes 0-{10 * MB - 1}/{25 * MB}", 10 * MB), (f"bytes {10 * MB}-{25 * MB - 1}/{25 * MB}", 15 * MB)]
    full = fake(lambda r: httpx.Response(403, json={"error": {"code": "spam_risk_too_many_pending_share"}}))
    with pytest.raises(RuntimeError, match="5 rascunhos"):
        tiktok.send_draft(video, client=full)


@pytest.fixture()
def short(tmp_path, monkeypatch):
    monkeypatch.setattr(logic, "OUTPUT_DIR", tmp_path / "output")
    folder = tmp_path / "output" / "live"
    folder.mkdir(parents=True)
    (folder / "video.mp4").write_bytes(b"x")
    (folder / "project.json").write_text(json.dumps({"video_path": str(folder / "video.mp4")}))
    (folder / "ia-plan.json").write_text(json.dumps({"approved": [dict(
        id="a", start=0, end=9, accepted=True, reason="r", confidence=1, kind="luta")], "aspect": "9:16", "publication": {
        "titles": ["Título A"], "description": "Desc.", "hashtags": ["#x", "#shorts"]}}))
    review = logic.load_review(folder)
    logic.save_review(folder, {**review, "aspect": "9:16"})
    (folder / "resultado.json").write_text(json.dumps({"video": str(folder / "video.mp4"), "notes": []}))
    drafts = []
    monkeypatch.setattr(tiktok, "send_draft", lambda video, progress=None, client=None: drafts.append(video) or "p1")
    monkeypatch.setattr(tiktok, "status", lambda publish_id, client=None: ("SEND_TO_USER_INBOX", ""))
    return folder, drafts


def finish(client, answer):
    job = web.jobs.JOBS[answer.headers["location"].rsplit("/", 1)[-1]]
    for _ in range(200):
        if job.done:
            break
        time.sleep(0.02)
    assert job.done, job.error
    return client.get(job.result_url.split("#")[0]).text


def test_da_chave_ate_a_caixa_de_entrada(short):
    folder, drafts = short
    client = TestClient(web.app, follow_redirects=False)
    page = client.get("/pronto/live").text
    assert "Client key" in page and "TIKTOK.md" in page
    client.post("/tiktok/chave", data={"nome": "live", "chave": "chave-do-app", "segredo": "segredo-do-app"})
    assert "Conectar ao TikTok" in client.get("/pronto/live").text
    assert client.get("/tiktok/conectar/live").headers["location"].startswith(tiktok.AUTH_URL)
    connect()
    page = client.get("/pronto/live").text
    assert "Mandar para o TikTok" in page and "Título A #x" in page and "#shorts" not in page.split("tt-legenda")[1][:300]
    page = finish(client, client.post("/tiktok/enviar/live"))
    assert "caixa de entrada" in page and len(drafts) == 1


def test_short_publicado_sozinho_vai_para_os_dois(short, monkeypatch):
    folder, drafts = short
    connect()
    monkeypatch.setattr(youtube, "upload", lambda *a: "yt1")
    monkeypatch.setattr(youtube, "account", lambda channel: {"nome": "Canal", "arroba": ""})
    web._publish_alone(folder, lambda f, t: None)
    assert youtube.sent(folder)["id"] == "yt1" and tiktok.sent(folder)["situacao"] == "caixa" and len(drafts) == 1
    web._publish_alone(folder, lambda f, t: None)
    assert len(drafts) == 1  # não manda duas vezes


def test_gerar_de_novo_nao_esquece_o_tiktok(short, monkeypatch):
    folder, drafts = short
    connect()
    web._publish_alone(folder, lambda f, t: None)
    monkeypatch.setattr("highlights.pipeline.export_plan", lambda *a, **k: folder / "video.mp4")
    monkeypatch.setattr("highlights.pipeline.make_publication_covers", lambda *a, **k: [])
    monkeypatch.setattr("highlights.pipeline.write_publication", lambda *a, **k: None)
    web.export_cut(folder, lambda f, t: None)
    assert tiktok.sent(folder)["situacao"] == "caixa"
    web._publish_alone(folder, lambda f, t: None)
    assert len(drafts) == 1
