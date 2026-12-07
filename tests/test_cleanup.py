"""Liberar espaço: só o que dá para refazer ou já foi publicado; a gravação original e o resto do corte ficam."""
import json

from fastapi.testclient import TestClient

from highlights import cleanup
from highlights.web import app as web, jobs, logic


def _cut(root, name, aspect="16:9", youtube=None, tiktok_sent=None, versions=("100000",)):
    folder = root / "output" / name / "cortes" / "01"
    folder.mkdir(parents=True)
    (folder.parent.parent / "project.json").write_text("{}")
    (folder / "ia-plan.json").write_text("{}")
    for stamp in versions:
        (folder / f"video-final-{stamp}.mp4").write_bytes(b"x" * 1000)
    result = {"video": str(folder / f"video-final-{versions[-1]}.mp4")}
    if youtube:
        result["youtube"] = {"id": youtube}
    if tiktok_sent:
        result["tiktok"] = {"id": tiktok_sent}
    (folder / "resultado.json").write_text(json.dumps(result))
    (folder / "revisao.json").write_text(json.dumps({"aspect": aspect, "items": []}))
    return folder


def test_apaga_publicado_versao_antiga_e_cache_e_guarda_o_resto(tmp_path, monkeypatch):
    monkeypatch.setattr(cleanup, "CACHE", tmp_path / "cache")
    (tmp_path / "cache" / "live").mkdir(parents=True)
    (tmp_path / "cache" / "live" / "mono.wav").write_bytes(b"a" * 500)
    published = _cut(tmp_path, "a", youtube="yt1")
    waiting = _cut(tmp_path, "b", versions=("100000", "110000"))           # não publicado, gerado duas vezes
    short = _cut(tmp_path, "c", "9:16", youtube="yt2")                     # Short no YouTube, TikTok ainda à mão
    on_tiktok = _cut(tmp_path, "d", "9:16", youtube="yt3", tiktok_sent="tt1")  # Short que o Pajau mandou ao TikTok
    found = cleanup.plan(tmp_path / "output")
    names = {str(v.relative_to(tmp_path / "output")) for v in found["videos"]}
    assert names == {"a/cortes/01/video-final-100000.mp4", "b/cortes/01/video-final-100000.mp4",
                     "d/cortes/01/video-final-100000.mp4"}
    assert found["total"] == 500 + 3000
    assert cleanup.run(tmp_path / "output") == 3500
    assert not (tmp_path / "cache").exists() and (published / "resultado.json").exists() and (on_tiktok / "capas").exists() is False
    assert (waiting / "video-final-110000.mp4").exists() and (short / "video-final-100000.mp4").exists()


def test_short_postado_a_mao_no_tiktok_entra_na_limpeza(tmp_path, monkeypatch):
    monkeypatch.setattr(logic, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setattr(cleanup, "CACHE", tmp_path / "cache")
    short = _cut(tmp_path, "c", "9:16", youtube="yt2")
    client = TestClient(web.app)
    page = client.get("/videos").text
    assert "Marcar: já postei no TikTok" in page and "/pronto/c--01" in page
    assert cleanup.plan(tmp_path / "output")["videos"] == []
    client.post("/videos/c--01/tiktok")
    assert "Já está no TikTok" in client.get("/videos").text
    assert cleanup.plan(tmp_path / "output")["videos"] == [short / "video-final-100000.mp4"]


def test_tela_mostra_limpa_e_nao_mexe_com_tarefa_rodando(tmp_path, monkeypatch):
    monkeypatch.setattr(logic, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setattr(cleanup, "CACHE", tmp_path / "cache")
    folder = _cut(tmp_path, "a", youtube="yt1")
    client = TestClient(web.app)
    busy = jobs.Job("Gerando", [("a", 0.0)])
    monkeypatch.setitem(jobs.JOBS, "x", busy)
    assert "Espere terminar" in client.get("/espaco").text
    client.post("/espaco/limpar")
    assert (folder / "video-final-100000.mp4").exists()
    busy.done = True
    page = client.post("/espaco/limpar", follow_redirects=True).text
    assert "liberados" in page and not (folder / "video-final-100000.mp4").exists()


def test_caminho_gravado_no_windows_nao_vira_versao_antiga(tmp_path, monkeypatch):
    monkeypatch.setattr(cleanup, "CACHE", tmp_path / "cache")
    folder = _cut(tmp_path, "a")
    (folder / "resultado.json").write_text(json.dumps({"video": r"C:\Users\eu\Pajau\output\a\cortes\01\video-final-100000.mp4"}))
    assert cleanup.plan(tmp_path / "output")["videos"] == []


def test_tela_videos_com_a_pasta_output_curta(tmp_path, monkeypatch):
    """07/12, Windows: OUTPUT_DIR é "output" (curto) e a capa está gravada com o caminho completo: a tela quebrava."""
    from PIL import Image
    folder = _cut(tmp_path, "a", youtube="yt1")
    (folder / "capas").mkdir()
    Image.new("RGB", (16, 9)).save(folder / "capas" / "capa-1.jpg")
    (folder / "capas" / "capas.json").write_text(json.dumps({"aspect": "16:9", "covers": [
        {"path": str((folder / "capas" / "capa-1.jpg").resolve()), "frame": "", "text": "x"}]}))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(logic, "OUTPUT_DIR", type(logic.OUTPUT_DIR)("output"))
    page = TestClient(web.app).get("/videos")
    assert page.status_code == 200 and "capa-1.jpg" in page.text
