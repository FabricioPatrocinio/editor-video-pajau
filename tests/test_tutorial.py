"""Modo tutorial (#38, etapa 1): ficha, passos da IA, texto e imagem congelada no FFmpeg."""
import json
import subprocess
from types import SimpleNamespace

from highlights.ai import intent
from highlights.ai import tutorial as tutorial_ai
from highlights.export import effects, tutorial
from highlights.export.ffmpeg import export_cuts
from highlights.models import Cut

LOOK = {"start": 1.0, "end": 11.0, "impact": 6.0, "effect": "lenta",
        "steps": [{"em": 3.0, "texto": "Cedo demais: ele defende", "efeito": ""},
                  {"em": 5.5, "texto": "Espere o brilho da espada", "efeito": "congelar"},
                  {"em": 8.0, "texto": "Agora: issen!", "efeito": "congelar"},
                  {"em": 30.0, "texto": "fora do trecho", "efeito": ""}]}


def test_ficha_do_tutorial_libera_o_erro_e_vai_para_a_ia():
    sheet = intent.clean({"tutorial": True, "mecanica": "o timing do Issen"})
    assert sheet["mostrar_derrotas"]  # o "cedo demais" não pode ser cortado
    assert "🎓 tutorial: o timing do Issen" in intent.chips(sheet, "9:16", 45, 1)
    assert "MODO TUTORIAL" in intent.for_planner(sheet) and "timing do Issen" in intent.for_planner(sheet)
    assert intent.clean({"tutorial": False, "mecanica": "x"})["mecanica"] == ""


def test_tempos_dos_passos_acompanham_a_lenta_e_o_congelamento():
    assert [s["texto"] for s in tutorial.steps(LOOK)] == ["Cedo demais: ele defende", "Espere o brilho da espada",
                                                          "Agora: issen!"]
    assert tutorial.extra(LOOK) == 2 * tutorial.FREEZE
    tips = tutorial.timed(LOOK, effects.sections(LOOK))
    assert tips[0][:2] == (2.0, 4.45) and tips[1][3] and tips[1][0] == 4.5  # o 1º sai antes do 2º entrar
    assert tips[2][0] == effects.moved(7.0, effects.sections(LOOK)) + tutorial.FREEZE  # depois da lenta e do 1º congelamento


def test_exporta_com_texto_e_imagem_parada(tmp_path):
    video = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30", "-f", "lavfi",
                    "-i", "sine=frequency=440:sample_rate=48000", "-t", "12", "-shortest", str(video)], check=True)
    [clip] = export_cuts(video, [Cut(start=1.0, end=11.0, score=1)], tmp_path / "out", "16:9", looks=[LOOK])
    streams = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of",
                                         "json", str(clip)], capture_output=True, text=True).stdout)["streams"]
    expected = 10 + effects.extra(LOOK)
    assert all(abs(float(s["duration"]) - expected) < 0.2 for s in streams)  # imagem e som juntos
    frozen = tutorial.timed(LOOK, effects.sections(LOOK))[1][0]
    frames = [subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{frozen + d:.2f}", "-i", str(clip), "-frames:v", "1",
                              "-vf", "scale=64:36", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
              for d in (0.5, 1.5)]  # depois da animação de entrada do texto
    assert max(abs(a - b) for a, b in zip(*frames)) <= 3  # a imagem ficou parada (só o ruído da compressão)
    assert "ESPERE O BRILHO" in (tmp_path / "out" / "clip_01_dica.ass").read_text(encoding="utf-8")


def test_ia_escreve_os_passos_e_a_lenta_vira_o_efeito_do_trecho(tmp_path, monkeypatch):
    video = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=5", "-t", "8",
                    str(video)], check=True)

    class Provider:
        def generate_plan(self, system, parts, schema, hint):
            return {"passos": [{"cena": 1, "em": 2.0, "texto": "Cedo demais", "efeito": ""},
                               {"cena": 1, "em": 4.0, "texto": "Agora!", "efeito": "lenta"},
                               {"cena": 1, "em": 99, "texto": "fora", "efeito": ""},
                               {"cena": 7, "em": 3.0, "texto": "cena que não existe", "efeito": ""}],
                    "titulos": ["Como fazer o Issen em Onimusha"]}, SimpleNamespace(text="uso")
    monkeypatch.setattr(tutorial_ai, "get_provider", lambda settings: Provider())
    monkeypatch.setattr(tutorial_ai.usage_ledger, "ensure_budget", lambda limit: None)
    monkeypatch.setattr(tutorial_ai.usage_ledger, "record", lambda usage: None)
    items, titles, used = tutorial_ai.teach(video, [{"start": 1.0, "end": 7.0}], "o issen", "ensina o issen", tmp_path)
    assert [s["texto"] for s in items[0]["steps"]] == ["Cedo demais", "Agora!"]
    assert items[0]["effect"] == "lenta" and items[0]["impact"] == 4.0
    assert titles == ["Como fazer o Issen em Onimusha"] and used == "uso"


def test_conferir_edita_os_passos(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from highlights.web import app as web
    review = {"items": [{"start": 10.0, "end": 20.0, "steps": [{"em": 12.0, "texto": "Cedo demais", "efeito": ""}]}],
              "tutorial": True}
    saved = []
    monkeypatch.setattr(web, "folder_of", lambda name: tmp_path)
    monkeypatch.setattr(web, "load_review", lambda folder: review)
    monkeypatch.setattr(web, "save_review", lambda folder, data: saved.append(json.loads(json.dumps(data))))
    monkeypatch.setattr(web, "_player", lambda request, folder, data, index: web.HTMLResponse("ok"))
    client = TestClient(web.app)
    url = "/conferir/x/trecho/0/passo"
    client.post(url, data={"n": "0", "texto": "  Cedo   demais: ele defende ", "efeito": "congelar", "delta": "0.5"})
    assert saved[-1]["items"][0]["steps"] == [{"em": 12.5, "texto": "Cedo demais: ele defende", "efeito": "congelar"}]
    review["items"][0] = saved[-1]["items"][0]
    client.post(url, data={"n": "0", "delta": "-50"})  # não sai do trecho
    assert saved[-1]["items"][0]["steps"][0]["em"] == 10.2
    review["items"][0] = saved[-1]["items"][0]
    client.post(url, data={"n": "-1", "texto": "Agora!"})
    assert [s["texto"] for s in saved[-1]["items"][0]["steps"]] == ["Cedo demais: ele defende", "Agora!"]
    review["items"][0] = saved[-1]["items"][0]
    client.post(url, data={"n": "1", "remover": "1"})
    assert len(saved[-1]["items"][0]["steps"]) == 1


def test_passo_do_comeco_espera_o_gancho_sair(tmp_path):
    video = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30", "-t", "8",
                    str(video)], check=True)
    look = {"start": 0.0, "end": 7.0, "steps": [{"em": 1.0, "texto": "Veja o ataque", "efeito": ""},
                                                {"em": 4.5, "texto": "Agora!", "efeito": ""}]}
    export_cuts(video, [Cut(start=0.0, end=7.0, score=1)], tmp_path / "out", "9:16", looks=[look],
                shorts={"follow": False, "punch": False, "subtitles": False}, hook="Você aperta cedo demais?")
    tips = (tmp_path / "out" / "clip_01_dica.ass").read_text(encoding="utf-8")
    assert "0:00:03.00" in tips and "0:00:01.00" not in tips  # entra quando o gancho sai
