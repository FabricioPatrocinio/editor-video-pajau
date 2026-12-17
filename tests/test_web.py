import json
import subprocess

import pytest
from fastapi.testclient import TestClient

from highlights.ai import intent
from highlights.web import app as web
from highlights.web import logic


@pytest.fixture()
def project(tmp_path, monkeypatch):
    """Uma análise falsa, com um vídeo de teste de 30 s."""
    monkeypatch.setattr(logic, "OUTPUT_DIR", tmp_path / "output")
    folder = tmp_path / "output" / "minha-live"
    folder.mkdir(parents=True)
    video = tmp_path / "live.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=10", "-t", "30",
                    str(video)], check=True)
    (folder / "project.json").write_text(json.dumps({"video_path": str(video)}))
    items = [dict(id="a", start=2.0, end=8.0, accepted=True, reason="golpe em t=5", confidence=0.9, kind="luta",
                  transition="corte", chapter="Boss 1", focus=0.5),
             dict(id="a", start=12.0, end=18.0, accepted=True, reason="reação", confidence=0.9, kind="reacao",
                  transition="fade", chapter="Vitória", focus=0.5)]
    (folder / "ia-plan.json").write_text(json.dumps({"summary": "Teste.", "approved": items, "publication": {
        "titles": ["Título A"], "description": "Desc.", "hashtags": ["#teste"]}}))
    return folder


def test_pagina_inicial_abre():
    page = TestClient(web.app).get("/")
    assert page.status_code == 200 and "Analisar o vídeo" in page.text


def test_escolher_video_nao_copia_nada(tmp_path, monkeypatch):
    from highlights.web import files
    monkeypatch.setattr(files, "can_choose", lambda: True)
    monkeypatch.setattr(files, "choose_file", lambda: "/videos/minha live.mkv")
    answer = TestClient(web.app).post("/escolher-arquivo").json()
    assert answer == {"caminho": "/videos/minha live.mkv", "sem_janela": False}
    video = tmp_path / "gravacao.mp4"
    video.write_bytes(b"x" * 10)
    monkeypatch.setattr(files, "MIN_SIZE", 1)
    monkeypatch.setattr(files, "video_folders", lambda: [tmp_path])
    assert "gravacao.mp4" in TestClient(web.app).get("/videos-recentes").text


def test_conferir_liga_desliga_e_ajusta(project):
    client = TestClient(web.app)
    page = client.get("/conferir/minha-live")
    assert page.status_code == 200 and "Gerar vídeo · 2 trechos" in page.text
    # Os dois pedaços têm o mesmo id: desligar um não pode desligar o outro.
    toggled = client.post("/conferir/minha-live/trecho/0/alternar")
    assert "Gerar vídeo · 1 trecho " in toggled.text
    assert json.loads((project / "revisao.json").read_text())["kept"] == [1]
    player = client.post("/conferir/minha-live/trecho/1/ajustar", data={"campo": "start", "delta": "-5"})
    assert player.status_code == 200 and "7 → " in player.text
    assert client.get("/conferir/minha-live/trecho/0").status_code == 200
    assert client.get("/conferir/minha-live/miniatura/0.jpg").headers["content-type"] == "image/jpeg"


def test_pronto_mostra_video_capas_e_troca_estilo(project):
    from highlights.export.covers import make_covers
    from highlights.pipeline import video_path
    items = logic.load_review(project)["items"]
    make_covers(video_path(project), [{"time": 5, "text": "Ninguém esperava", "why": "luta"}], items,
                project / "capas", "16:9")
    final = project / "video-final.mp4"
    final.write_bytes(b"x")
    (project / "resultado.json").write_text(json.dumps({"video": str(final), "notes": []}))
    client = TestClient(web.app)
    page = client.get("/pronto/minha-live")
    assert page.status_code == 200 and "Baixar vídeo" in page.text and "Título A" in page.text
    changed = client.post("/pronto/minha-live/capa", data={"n": "1", "cor": "ciano", "fonte": "luckiest"})
    cover = json.loads((project / "capas" / "capas.json").read_text())["covers"][0]
    assert changed.status_code == 200 and cover["color"] == "ciano" and cover["font"] == "luckiest"


def test_arquivo_fora_da_analise_e_bloqueado(project):
    assert TestClient(web.app).get("/arquivo/minha-live/../../live.mp4").status_code == 404
    assert TestClient(web.app).get("/conferir/..%2F..").status_code == 404


def test_fluxo_completo_pedido_conferir_gerar_pronto(tmp_path, monkeypatch):
    """Do formulário ao vídeo pronto, com uma IA de mentira (não gasta tokens)."""
    import time
    from types import SimpleNamespace
    from highlights import pipeline
    from highlights.web import jobs

    monkeypatch.setattr(logic, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setenv("PAJAU_CAPA_IA", "false")
    monkeypatch.setenv("PAJAU_MODO", "picos")
    monkeypatch.setattr("highlights.ai.config.check_ai_ready", lambda *a: "")
    monkeypatch.setattr(web, "save_settings", lambda s: s)
    monkeypatch.setattr(web, "SHORT_SOURCE", 0)
    monkeypatch.setattr(intent, "read_request", lambda *a: (intent.clean({}), ""))
    video = tmp_path / "live.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=10", "-f", "lavfi",
                    "-i", "sine", "-t", "20", str(video)], check=True)
    folder = tmp_path / "output" / "live-teste"

    def fake_candidates(source, target, skip, progress):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "project.json").write_text(json.dumps({"video_path": str(video)}))
        progress(0.5, "lendo")
        return folder, []

    sent = []

    def fake_plan(output, candidates, brief, avoid, target, aspect, progress=None, sheet=None, channel="", used=(), quality=True, choice="pt"):
        sent.append(channel)
        items = [dict(id="x", start=1.0, end=5.0, accepted=True, reason="ok", confidence=1, kind="luta",
                      transition="corte", chapter="Luta", focus=0.5)]
        (output / "ia-plan.json").write_text(json.dumps({"summary": "Resumo.", "approved": items,
                                                         "publication": {"titles": ["T"], "description": "D"}}))
        return SimpleNamespace(items=items, summary="Resumo.", usage="")

    monkeypatch.setattr(pipeline, "find_candidates", fake_candidates)
    monkeypatch.setattr(pipeline, "plan_with_ai", fake_plan)
    client = TestClient(web.app)

    def finish(response):
        assert response.status_code == 303
        job = jobs.JOBS[response.headers["location"].rsplit("/", 1)[1]]
        for _ in range(300):
            if job.done or job.error:
                break
            time.sleep(0.1)
        assert not job.error, job.error
        return finish_url(job.result_url)

    def finish_url(url):  # depois de ler o pedido, a análise é outra tarefa
        return finish(SimpleNamespace(status_code=303, headers={"location": url})) if url.startswith("/progresso/") else url

    url = finish(client.post("/analisar", data={"caminho": str(video), "formato": "16:9", "duracao": "1",
                                                "pedido": "tudo"}, follow_redirects=False))
    assert url == "/conferir/live-teste--01" and "Gerar vídeo · 1 trecho" in client.get(url).text
    url = finish(client.post("/gerar/live-teste--01", follow_redirects=False))
    page = client.get(url)
    assert url == "/pronto/live-teste--01" and "Baixar vídeo" in page.text and "capa-1.jpg" in page.text

    # Segundo vídeo da mesma live: vira o corte 02, sem apagar o 01.
    from highlights.channel import last_used, save_channel
    mine, other = save_channel("Receitas da Vó", "Receitas fáceis")["id"], save_channel("Outro", "Carros")["id"]
    url = finish(client.post("/analisar", data={"caminho": str(video), "formato": "9:16", "duracao": "30", "canal": mine,
                                                "pedido": "outro boss"}, follow_redirects=False))
    assert "Receitas fáceis" in sent[-1] and "Carros" not in sent[-1] and sent[0] == ""
    assert "📺 Receitas da Vó" in client.get(url).text and last_used() == mine != other
    assert url == "/conferir/live-teste--02" and (folder / "cortes" / "01" / "resultado.json").exists()
    home = client.get("/").text
    assert "Novo vídeo desta live" in home and "outro boss" in home and "📱" in home
    assert f'value="{video}"' in client.get("/?live=live-teste").text


def test_nomes_de_corte_nao_saem_da_pasta(project):
    for name in ["minha-live--../..", "minha-live--01/../../x", "..--01", "minha-live--abc"]:
        assert TestClient(web.app).get(f"/conferir/{name}").status_code == 404


def test_varios_shorts_de_uma_vez(tmp_path, monkeypatch):
    """Pedir 3 Shorts: cada momento vira um corte; 'Gerar todos' faz os 3."""
    import time
    from types import SimpleNamespace
    from highlights import pipeline
    from highlights.ai.plan import Candidate
    from highlights.web import jobs

    monkeypatch.setattr(logic, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setenv("PAJAU_CAPA_IA", "false")
    monkeypatch.setenv("PAJAU_MODO", "picos")
    monkeypatch.setattr("highlights.ai.config.check_ai_ready", lambda *a: "")
    monkeypatch.setattr(web, "save_settings", lambda s: s)
    monkeypatch.setattr(web, "SHORT_SOURCE", 0)
    monkeypatch.setattr(intent, "read_request", lambda *a: (intent.clean({}), ""))
    video = tmp_path / "live.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=10", "-f", "lavfi",
                    "-i", "sine", "-t", "30", str(video)], check=True)
    folder = tmp_path / "output" / "live-lote"

    def fake_candidates(source, target, skip, progress):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "project.json").write_text(json.dumps({"video_path": str(video)}))
        return folder, [Candidate(f"c{i}", start, start + 4, 1.0 - i / 10, []) for i, start in enumerate((2, 10, 20))]

    def fake_plan(output, candidates, brief, avoid, target, aspect, progress=None, sheet=None, channel="", used=(), quality=True, choice="pt"):
        c = candidates[0]
        items = [dict(id=c.id, start=c.start, end=c.end, accepted=True, reason="ok", confidence=1, kind="luta",
                      transition="corte", chapter=f"Momento {c.id}", focus=0.5)]
        (output / "ia-plan.json").write_text(json.dumps({"summary": "", "approved": items, "publication": {
            "titles": [f"Título {c.id}"], "description": "D", "hook": f"gancho {c.id}"}}))
        return SimpleNamespace(items=items, summary="", usage="")

    monkeypatch.setattr(pipeline, "find_candidates", fake_candidates)
    monkeypatch.setattr(pipeline, "plan_with_ai", fake_plan)
    client = TestClient(web.app)

    def finish(response):
        job = jobs.JOBS[response.headers["location"].rsplit("/", 1)[1]]
        for _ in range(600):
            if job.done or job.error:
                break
            time.sleep(0.1)
        assert not job.error, job.error
        url = job.result_url
        return finish(SimpleNamespace(headers={"location": url})) if url.startswith("/progresso/") else url

    url = finish(client.post("/analisar", data={"caminho": str(video), "formato": "9:16", "duracao": "4",
                                                "quantidade": "3", "pedido": "bosses"}, follow_redirects=False))
    page = client.get(url).text
    assert url.startswith("/lote/live-lote/") and "Seus 3 Shorts" in page and "gancho c1" in page
    url = finish(client.post(url + "/gerar", follow_redirects=False))
    assert client.get(url).text.count("Ver pronto") == 3
    assert all((folder / "cortes" / n / "resultado.json").exists() for n in ("01", "02", "03"))
    # #44: dá para andar entre os Shorts e voltar ao lote; mexer depois de gerar pede para gerar de novo
    lote = url
    first = folder / "cortes" / "01"
    name = web.web_name(first)
    page = client.get(f"/pronto/{name}").text
    assert "Voltar aos 3 Shorts" in page and "Short 1 de 3" in page and "Próximo Short" in page
    assert "Short 2 de 3" in client.get(f"/conferir/{web.web_name(folder / 'cortes' / '02')}").text
    assert "pronto" in client.get(lote).text and "gerar de novo" not in client.get(lote).text
    review = logic.load_review(first)
    review["items"][0]["end"] -= 1
    logic.save_review(first, review)
    page = client.get(lote).text
    assert "mudou, gerar de novo" in page and "o que falta" in page
    assert "/conferir/" in web._batch_nav(folder / "cortes" / "03")["next"]  # o próximo do último é o 1º, que mudou
    finish(client.post(lote + "/gerar", follow_redirects=False))
    assert "gerar de novo" not in client.get(lote).text


def test_trocar_e_incluir_reserva(project):
    plan = json.loads((project / "ia-plan.json").read_text())
    plan["reservas"] = [dict(plan["approved"][0], start=20.0, end=25.0, chapter="Plano B"),
                        dict(plan["approved"][0], start=9.0, end=11.0, chapter="Plano C")]
    (project / "ia-plan.json").write_text(json.dumps(plan))
    client = TestClient(web.app)
    page = client.get("/conferir/minha-live").text
    assert "Outras opções" in page and "Gerar vídeo · 2 trechos" in page
    assert "Ponha outro no lugar" in client.get("/conferir/minha-live/trecho/0").text
    client.post("/conferir/minha-live/trecho/0/alternar")  # desliga e depois troca: volta ligado, no mesmo lugar
    client.post("/conferir/minha-live/trecho/0/trocar", data={"por": "2"})
    names = lambda: [i["chapter"] for i in logic.kept_items(logic.load_review(project))]
    assert names() == ["Plano B", "Vitória"]
    client.post("/conferir/minha-live/trecho/3/incluir")
    assert names() == ["Plano C", "Plano B", "Vitória"]
    assert client.post("/conferir/minha-live/trecho/0/trocar", data={"por": "1"}).status_code == 400


def test_previa_do_short_e_vertical(project):
    review = logic.load_review(project)
    review.update(aspect="9:16", shorts={"layout": "jogo", "zoom": 35, "follow": True})
    logic.save_review(project, review)
    assert TestClient(web.app).get("/conferir/minha-live/trecho/0").status_code == 200
    clip = next((project / "previas").glob("short-*.mp4"))
    size = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                           "-of", "csv=p=0", str(clip)], capture_output=True, text=True).stdout.strip()
    assert size == "540,960"


def test_tamanho_da_camera_muda_no_conferir_com_foto_na_hora(project, monkeypatch):
    monkeypatch.setattr(web, "save_settings", lambda s: s)
    review = logic.load_review(project)
    review.update(aspect="9:16", shorts={"layout": "camera", "corner": "inferior direito", "follow": False})
    logic.save_review(project, review)
    answer = TestClient(web.app).post("/conferir/minha-live/trecho/0/camera", data={"altura": "90"})
    assert answer.status_code == 200 and "camera.jpg" in answer.text and "Ver em vídeo" in answer.text
    assert logic.load_review(project)["shorts"]["camera_height"] == 55


def test_video_ja_gerado_nao_vira_gravacao(tmp_path, monkeypatch):
    from highlights.web import files
    for name in ("video-final-083625.mp4", "video-final-083625 (1).mp4", "original.mp4"):
        (tmp_path / name).write_bytes(b"x" * 10)
    monkeypatch.setattr(files, "MIN_SIZE", 1)
    monkeypatch.setattr(files, "video_folders", lambda: [tmp_path])
    assert [v["name"] for v in files.recent_videos()] == ["original.mp4"]
    short = tmp_path / "short.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=5", "-t", "2",
                    str(short)], check=True)
    answer = TestClient(web.app).post("/previa-short", data={"caminho": str(short), "layout": "camera"})
    assert "já é vertical" in answer.text


def test_video_escolhido_aparece_com_imagem_e_sem_caminho(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    video = tmp_path / "minha live.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=5", "-t", "6",
                    str(video)], check=True)
    client = TestClient(web.app)
    card = client.post("/video-escolhido", data={"caminho": str(video)}).text
    assert "minha live.mp4" in card and "0:06" in card and str(tmp_path) not in card and "video-escolhido.jpg" in card
    assert client.get("/video-escolhido.jpg").status_code == 200
    assert "Não consegui abrir" in client.post("/video-escolhido", data={"caminho": str(tmp_path / "nada.mp4")}).text
    monkeypatch.setattr("highlights.analysis.camera.cameras_for", lambda path: [{}, {}])
    assert client.post("/procurar-camera", data={"caminho": str(video)}).json() == {"cameras": 2}


def test_nome_da_live_com_dois_tracos(project, monkeypatch, capsys):
    """#51: o arquivo da Twitch virou uma pasta com "--" no nome, e a tela não achava o corte."""
    import shutil
    live = project.parent / "2960376129-0c29-4b33--5de41c2644"
    shutil.copytree(project, live)
    shutil.copytree(project, live / "cortes" / "02")
    client = TestClient(web.app)
    for folder in (live, live / "cortes" / "02"):
        assert logic.project_dir(web.web_name(folder)) == folder.resolve()
        assert client.get(f"/conferir/{web.web_name(folder)}").status_code == 200
    digits = project.parent / "live--1234567890"  # o código do fim também pode sair só com números
    shutil.copytree(project, digits)
    assert logic.project_dir(digits.name) == digits.resolve()
    # Quando não acha mesmo: a tela explica, e o erro aparece no terminal e no registro.
    from highlights import log
    answer = client.get("/conferir/nao-existe--02", headers={"accept": "text/html"})
    assert answer.status_code == 404 and "Voltar ao início" in answer.text
    assert "Análise não encontrada" in capsys.readouterr().out and "nao-existe--02" in log.read()[0]["onde"]
