"""Publicar no YouTube, com um YouTube de mentira: nenhum teste usa a internet."""
import json
import time
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from highlights import youtube
from highlights.youtube import channel_agenda as real_channel_agenda  # o conftest troca a de verdade
from highlights.web import app as web
from highlights.web import jobs, logic

KEY = json.dumps({"installed": {"client_id": "id", "client_secret": "segredo"}})
BACK = "http://127.0.0.1:7860/youtube/voltar"


def fake(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def connect(channel="", vence=999):
    youtube.save_key(KEY)
    data = youtube._load()
    data["contas"]["UC1"] = {"nome": "Canal", "arroba": "@canal", "acesso": "a", "renovar": "r", "vence": time.time() + vence}
    youtube._save(data)
    youtube.set_options(channel, conta="UC1")


def test_chave_errada_explica_o_que_fazer():
    with pytest.raises(RuntimeError, match="App para computador"):
        youtube.save_key(json.dumps({"web": {"client_id": "x"}}))
    for text in ("oi", "[]", "{}"):
        with pytest.raises(RuntimeError, match="não é o arquivo"):
            youtube.save_key(text)
    assert not youtube.configured()
    youtube.save_key(KEY)
    assert youtube.configured() and youtube.FILE.stat().st_mode & 0o077 == 0


def test_cada_canal_com_a_sua_conta_e_o_arroba_confere():
    youtube.save_key(KEY)

    def google(request):
        if request.url.path == "/token":
            assert b"code_verifier=" in request.content
            return httpx.Response(200, json={"access_token": "a", "refresh_token": "r", "expires_in": 3600})
        return httpx.Response(200, json={"items": [{"id": "UC9", "snippet": {"title": "Vergil", "customUrl": "@vergil"}}]})

    def login(channel, handle):
        state = parse_qs(urlparse(youtube.login_url(channel, "/pronto/x", BACK)).query)["state"][0]
        return youtube.finish_login("codigo", state, handle, fake(google))

    with pytest.raises(RuntimeError, match="mas este vídeo é do @onimusha"):
        login("b", "@onimusha")
    assert youtube.account("b") is None
    login("a", "@Vergil")
    assert youtube.account("a")["nome"] == "Vergil" and youtube.account("b") is None and not youtube.publishes_alone("a")
    youtube.set_options("a", sozinho=True)
    assert youtube.publishes_alone("a") and youtube.options("a")["visibilidade"] == "publico"
    youtube.disconnect("a")
    assert youtube.account("a") is None and not youtube._load()["contas"]


def test_internet_cai_no_meio_e_o_envio_continua_de_onde_parou(tmp_path, monkeypatch):
    connect(vence=-1)
    monkeypatch.setattr(youtube, "CHUNK", 4)
    video = tmp_path / "v.mp4"
    video.write_bytes(b"0123456789")
    received, starts, drops = bytearray(), [], [1, 1]

    def api(request):
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "novo", "expires_in": 3600})
        assert request.headers["authorization"] == "Bearer novo"
        if request.method == "POST":
            starts.append(json.loads(request.content)["status"]["privacyStatus"])
            return httpx.Response(200, headers={"location": "https://upload.example/sessao"})
        if request.content:
            assert request.headers["content-range"].startswith(f"bytes {len(received)}-")
            received.extend(request.content)
            if len(received) == 8 and drops:  # chegou lá, mas a resposta se perdeu
                drops.pop()
                raise httpx.ReadTimeout("caiu")
        elif drops:
            drops.pop()
            return httpx.Response(503)
        if len(received) < 10:
            return httpx.Response(308, headers={"range": f"bytes=0-{len(received) - 1}"})
        return httpx.Response(200, json={"id": "abc"})

    meta = youtube.video_metadata("Título <legal>", "Desc", "publico", vertical=True)
    assert meta["snippet"]["title"] == "Título ‹legal›" and meta["snippet"]["description"].endswith("#Shorts")
    assert youtube.upload(video, meta, "", client=fake(api)) == "abc"
    assert bytes(received) == b"0123456789" and starts == ["public"]  # um vídeo só, sem repetir nem pular nada


def test_erros_do_youtube_em_palavras_simples(tmp_path):
    connect()
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    refuse = lambda reason: fake(lambda r: httpx.Response(403, json={"error": {"message": "m", "errors": [{"reason": reason}]}}))
    for reason, text in (("quotaExceeded", "chave acabou"), ("uploadLimitExceeded", "seu canal"), ("accessNotConfigured", "passo 2")):
        with pytest.raises(RuntimeError, match=text):
            youtube.upload(video, {}, "", client=refuse(reason))
    assert "verify" in youtube.set_thumbnail("abc", video, "", refuse("forbidden"))
    connect(vence=-1)
    with pytest.raises(RuntimeError, match="Publicar app"):
        youtube.upload(video, {}, "", client=fake(lambda r: httpx.Response(400, json={"error": "invalid_grant"})))


def test_agendado_e_espacado(tmp_path):
    meta = youtube.video_metadata("T", "á" * 5000, "publico", publish_at="2027-01-01T18:00:00-03:00")
    assert meta["status"]["privacyStatus"] == "private" and meta["status"]["publishAt"].startswith("2027")
    assert len(meta["snippet"]["description"].encode()) <= 5000
    connect()
    now = datetime(2027, 1, 5, 17, 0).astimezone()
    hour = lambda short=False: youtube.next_free("", short, now)[:16]
    assert hour() == "2027-01-05T18:00"
    youtube._book("", now.isoformat(), short=False)  # um vídeo longo foi ao ar agora: o próximo longo só amanhã
    assert hour() == "2027-01-06T18:00" and hour(True) == "2027-01-05T18:00"  # o Short não disputa com ele
    youtube._book("", "2027-01-05T18:00:00" + now.isoformat()[19:], short=True)
    assert hour(True) == "2027-01-05T21:00"  # 3 h depois do outro Short
    youtube._book("", "2027-01-05T18:00:00" + now.isoformat()[19:], short=True, keep=False)  # o envio falhou
    assert hour(True) == "2027-01-05T18:00"
    assert youtube.read_hours("12h, 18:30 e 9, 99") == ["09:00", "12:00", "18:30"] and youtube.read_hours("de noite") == []


@pytest.fixture()
def ready(tmp_path, monkeypatch):
    monkeypatch.setattr(logic, "OUTPUT_DIR", tmp_path / "output")
    folder = tmp_path / "output" / "live"
    folder.mkdir(parents=True)
    (folder / "video.mp4").write_bytes(b"x")
    (folder / "project.json").write_text(json.dumps({"video_path": str(folder / "video.mp4")}))
    (folder / "ia-plan.json").write_text(json.dumps({"approved": [dict(
        id="a", start=0, end=9, accepted=True, reason="r", confidence=1, kind="luta")], "publication": {
        "titles": ["Título A", "Título B"], "description": "Desc.", "hashtags": ["#x"]}}))
    (folder / "resultado.json").write_text(json.dumps({"video": str(folder / "video.mp4"), "notes": []}))
    calls = []
    monkeypatch.setattr(youtube, "upload", lambda video, meta, channel, *a: calls.append(meta) or f"id{len(calls)}")
    return folder, calls


def finish(client, answer):
    job = jobs.JOBS[answer.headers["location"].rsplit("/", 1)[1]]
    for _ in range(200):
        if job.done or job.error:
            break
        time.sleep(0.02)
    assert job.done, job.error
    return client.get(job.result_url.split("#")[0]).text


def test_da_chave_ate_o_video_no_ar(ready, monkeypatch):
    folder, calls = ready
    client = TestClient(web.app, follow_redirects=False)
    assert "Já tenho o arquivo da chave" in client.get("/pronto/live").text
    client.post("/youtube/chave", data={"nome": "live"}, files={"arquivo": ("c.json", "oi")})
    assert "não é o arquivo" in client.get("/pronto/live").text
    client.post("/youtube/chave", data={"nome": "live"}, files={"arquivo": ("c.json", KEY)})
    assert "Conectar ao YouTube" in client.get("/pronto/live").text
    assert client.get("/youtube/conectar/live").headers["location"].startswith(youtube.AUTH_URL)
    connect()
    assert "Publicar no YouTube" in client.get("/pronto/live").text
    page = finish(client, client.post("/youtube/publicar/live", data={"titulo": "Meu título", "descricao": "Minha descrição",
                                                                             "visibilidade": "ja"}))
    assert "No ar" in page and "https://youtu.be/id1" in page
    assert calls[0]["snippet"]["title"] == "Meu título" and calls[0]["status"]["privacyStatus"] == "public"
    assert calls[0]["snippet"]["description"] == "Minha descrição" and "Minha descrição" in page
    swapped = []
    monkeypatch.setattr(youtube, "set_thumbnail", lambda video, image, channel: swapped.append((video, image.name)) or "")
    cover = folder / "capas" / "capa-1.jpg"
    cover.parent.mkdir(exist_ok=True)
    Image.new("RGB", (16, 9)).save(cover)
    (folder / "capas" / "capas.json").write_text(json.dumps({"covers": [{"path": str(cover)}]}))
    client.post("/youtube/capa/live")
    assert swapped == [("id1", "capa-1.jpg")] and "Capa trocada" in client.get("/pronto/live").text and len(calls) == 1
    client.post("/youtube/horarios", data={"nome": "live", "horarios": "10h e 20h"})
    page = finish(client, client.post("/youtube/publicar/live", data={"titulo": "T", "visibilidade": "fila"}))
    assert "Agendado" in page and "10:00, 20:00" in page and calls.pop()["status"]["privacyStatus"] == "private"
    client.post("/youtube/publicar/live", data={"titulo": "T", "visibilidade": "agendar", "agendar": "2020-01-01T10:00"})
    assert "ainda vão chegar" in client.get("/pronto/live").text and len(calls) == 1


def test_outro_site_nao_publica(ready):
    connect()
    client = TestClient(web.app, follow_redirects=False)
    for headers in ({"origin": "https://mau.example"}, {"sec-fetch-site": "cross-site"}):
        assert client.post("/youtube/publicar/live", data={"titulo": "T"}, headers=headers).status_code == 403
    assert not ready[1]


def test_publica_sozinho_uma_vez_so_e_falha_nao_perde_o_video(ready, monkeypatch):
    folder, calls = ready
    connect()
    client = TestClient(web.app, follow_redirects=False)
    monkeypatch.setattr("highlights.pipeline.export_plan", lambda *a, **k: folder / "video.mp4")
    monkeypatch.setattr("highlights.pipeline.make_publication_covers", lambda *a, **k: [])
    finish(client, client.post("/gerar/live"))
    assert not calls and "Gerar vídeo" in client.get("/conferir/live").text  # desligado: gerar não publica
    client.post("/youtube/sozinho", data={"canal": "", "sozinho": "on"})
    assert "Gerar e publicar" in client.get("/conferir/live").text
    good = youtube.upload

    def broken(*a):
        raise RuntimeError("sem internet")

    monkeypatch.setattr(youtube, "upload", broken)
    page = finish(client, client.post("/gerar/live"))
    assert "sem internet" in page and "Baixar vídeo" in page and "Publicar no YouTube" in page
    monkeypatch.setattr(youtube, "upload", good)
    assert "já tiver o HD pronto" in finish(client, client.post("/gerar/live")) and calls[0]["snippet"]["title"] == "Título A"
    assert calls[0]["status"]["privacyStatus"] == "private" and calls[0]["status"]["publishAt"]  # estreia nítido
    assert "já tiver o HD pronto" in finish(client, client.post("/gerar/live")) and len(calls) == 1  # gerar de novo não duplica


def test_tres_shorts_um_agora_e_os_outros_na_agenda(ready, monkeypatch):
    folder, calls = ready
    connect()
    cuts = []
    for number in ("01", "02", "03"):
        cut = folder / "cortes" / number
        cut.mkdir(parents=True)
        for name in ("project.json", "ia-plan.json", "resultado.json"):
            (cut / name).write_text((folder / name).read_text())
        (cut / "pedido.json").write_text(json.dumps({"lote": "L"}))
        cuts.append(cut)
    client = TestClient(web.app, follow_redirects=False)
    assert "1º agora, os outros nos próximos horários" in client.get("/lote/live/L").text
    finish(client, client.post("/lote/live/L/publicar", data={"lancamento": "primeiro"}))
    sent = [youtube.sent(cut) for cut in cuts]
    assert [c["status"]["privacyStatus"] for c in calls] == ["private"] * 3
    assert sent[0]["hd"] and sent[0]["agendado"] < sent[1]["agendado"] < sent[2]["agendado"] and not sent[1]["hd"]
    assert "Publicar" not in client.get("/lote/live/L").text  # já foram todos


def test_numeros_do_proprio_canal_vao_para_os_titulos(ready):
    from highlights.channel import channel_prompt
    connect()
    born = lambda days: (datetime.now().astimezone() - timedelta(days=days)).isoformat()

    def api(request):
        path = request.url.path.rsplit("/", 1)[-1]
        if path == "channels":
            return httpx.Response(200, json={"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]})
        if path == "playlistItems":
            return httpx.Response(200, json={"items": [{"contentDetails": {"videoId": v}} for v in ("a", "b")]})
        return httpx.Response(200, json={"items": [
            {"snippet": {"title": "Velho e grande", "publishedAt": born(100)}, "statistics": {"viewCount": "1000"},
             "contentDetails": {"duration": "PT12M3S"}},
            {"snippet": {"title": "Novo que pegou", "publishedAt": born(2)}, "statistics": {"viewCount": "400", "likeCount": "40"},
             "contentDetails": {"duration": "PT14M"}}]})

    stats = youtube.channel_stats("", fake(api))
    assert [s["por_dia"] for s in stats] == [10.0, 200.0] and stats[0]["segundos"] == 723
    channel = {"nome": "", "sobre": "", "inscritos": 0, "shorts": [], "videos": [], "desempenho": stats}
    text = channel_prompt(channel, "16:9")
    assert text.index("Novo que pegou") < text.index("Velho e grande") and "40 likes" in text
    assert channel_prompt(channel, "9:16") == ""  # vídeos longos não falam pelos Shorts


def test_ritmo_conta_o_que_ja_esta_no_canal(monkeypatch):
    connect()
    now = datetime(2027, 1, 5, 17, 0).astimezone()
    iso = lambda h, m=0: datetime(2027, 1, 5, h, m).astimezone().isoformat()
    item = lambda when, seconds, **status: {"snippet": {"publishedAt": when}, "contentDetails": {"duration": f"PT{seconds}S"},
                                           "status": {"privacyStatus": "public", **status}}
    items = [item(iso(16, 30), 40),                                                  # Short no ar há meia hora
             item(iso(9), 40, privacyStatus="private", publishAt=iso(21)),           # Short agendado no Studio
             item(iso(10), 40, privacyStatus="private"),                             # rascunho: não conta
             item(iso(8), 900)]                                                      # vídeo longo de manhã
    agenda = youtube.agenda_from(items, now)
    assert sorted(agenda) == sorted([(datetime.fromisoformat(iso(16, 30)), True), (datetime.fromisoformat(iso(21)), True),
                                     (datetime.fromisoformat(iso(8)), False)])
    monkeypatch.setattr(youtube, "channel_agenda", lambda channel: agenda)
    when, why = youtube.best_moment("", True, timedelta(minutes=20), now)
    assert when[:16] == "2027-01-06T12:00" and "há 30 min" in why  # 18h encosta no das 16:30 e 21h já tem Short
    when, why = youtube.best_moment("", False, timedelta(minutes=20), now)
    assert when[:16] == "2027-01-06T12:00" and "vídeo longo" in why  # já saiu um longo hoje
    monkeypatch.setattr(youtube, "channel_agenda", lambda channel: [])
    assert youtube.best_moment("", True, timedelta(minutes=20), now) == ((now + timedelta(minutes=20)).isoformat(timespec="seconds"), "")


def test_sugere_horarios_so_com_dados_suficientes():
    post = lambda hour, per_day: {"hora": hour, "por_dia": per_day, "segundos": 40}
    few = [post(18, 100)] * 5
    assert youtube.best_hours(few, True) == []
    many = [post(18, 100), post(18, 90), post(21, 300), post(21, 280), post(12, 5), post(12, 8), post(9, 50), post(9, 60),
            post(15, 1), post(15, 2), post(3, 999)]  # 3h: um só vídeo, pode ser sorte
    assert youtube.best_hours(many, True) == ["09:00", "18:00", "21:00"] and youtube.best_hours(many, False) == []


def test_agenda_de_verdade_le_o_canal_sem_abrir_a_conexao_duas_vezes():
    """No Windows, a leitura falhava sempre ("Cannot open a client instance more than once") e o ritmo ficava cego."""
    connect()
    soon = (datetime.now().astimezone() + timedelta(hours=5)).isoformat()

    def api(request):
        path = request.url.path.rsplit("/", 1)[-1]
        if path == "channels":
            return httpx.Response(200, json={"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]})
        if path == "playlistItems":
            return httpx.Response(200, json={"items": [{"contentDetails": {"videoId": "a"}}]})
        return httpx.Response(200, json={"items": [{"snippet": {"publishedAt": soon}, "contentDetails": {"duration": "PT40S"},
                                                    "status": {"privacyStatus": "private", "publishAt": soon}}]})

    youtube._AGENDA.clear()
    found = real_channel_agenda("", fake(api))
    assert len(found) == 1 and found[0][1] is True  # o Short agendado no Studio entrou na agenda
    assert youtube._AGENDA[""][1] == found


def test_google_recusa_antes_da_hora_renova_e_tenta_de_novo():
    """Windows e Linux no mesmo PC: o relógio sobe adiantado e o acesso guardado parece valer por horas (06/12)."""
    connect(vence=3 * 3600)
    seen = []

    def google(request):
        seen.append((request.url.path, request.headers.get("authorization")))
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "novo", "expires_in": 3600})
        if request.headers.get("authorization") != "Bearer novo":
            return httpx.Response(401, json={"error": {"message": "Request had invalid authentication credentials."}})
        return httpx.Response(200, json={"items": [{"status": {"uploadStatus": "processed"}}]})

    assert youtube.processed("v1", "", fake(google))
    assert [path.rsplit("/", 1)[-1] for path, _ in seen] == ["videos", "token", "videos"]
    assert youtube._load()["contas"]["UC1"]["acesso"] == "novo"
    # Se nem renovando o Google aceita, o aviso manda conectar de novo (e não fica tentando para sempre).
    connect(vence=3 * 3600)
    with pytest.raises(RuntimeError, match="conecte de novo"):
        youtube.processed("v1", "", fake(lambda r: httpx.Response(401, json={})))
