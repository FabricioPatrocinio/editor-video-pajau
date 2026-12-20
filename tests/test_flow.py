"""Cenas que correm, duração respeitada, cutscene no lugar, efeito no golpe e a barra de vida certa."""
import json
import subprocess

import numpy as np
import pytest

from highlights import montage, pipeline
from highlights.ai.plan import Candidate
from highlights.analysis import health, rules
from highlights.export import effects


def item(start, end, **more):
    return {"id": "a", "start": float(start), "end": float(end), "transition": "corte", "chapter": "", "confidence": 0.8, **more}


def spans(items):
    return [(i["start"], i["end"]) for i in items]


def length(items):
    return sum(i["end"] - i["start"] for i in items)


def test_pedacos_da_mesma_luta_viram_um_e_chegam_na_duracao():
    # O Short de 45 s que saiu com 10 s: três pedaços de 3 s numa luta de 4 min.
    clean, _ = montage.flow([item(90, 93), item(116, 119), item(124, 127)], [], [(112, 114, "golpe sofrido")], {"a": (0, 240)},
                            45, "9:16", lead=True)
    assert 40 <= length(clean) <= 47 and len(clean) <= 2
    assert clean[-1]["end"] == 127                                           # o final escolhido não muda
    assert all(i["end"] <= 112 or i["start"] >= 114 for i in clean)            # e nada do que é proibido entra


def test_so_cresce_onde_pode_e_chama_reserva():
    clean, spare = montage.flow([item(0, 10), item(30, 40)], [item(100, 115, id="b")],
                                [(10, 30, "surra")], {"a": (0, 40), "b": (100, 115)}, 35, "9:16")
    assert (100, 115) in spans(clean) and not spare and spans(clean)[-1] == (30, 40)
    cut = item(50, 70, cinematic="encontro")
    assert montage.flow([item(0, 10), cut], [], [], {"a": (0, 200)}, 60, "16:9")[0][1] == cut  # cutscene não cresce


def test_cena_do_jogo_so_no_encontro_e_na_vitoria():
    play, meet = item(100, 400), item(0, 76, cinematic="encontro")
    win, other = item(400, 440, cinematic="vitoria"), item(500, 560, cinematic="outra", id="b")
    kept, removed = montage.cutscenes([meet, play, win, other], [], 600, "16:9")
    assert spans(kept) == [(46, 76), (100, 400), (400, 420)] and len(removed) == 3  # vídeo longo conta a história
    kept, _ = montage.cutscenes([meet, play, win, other], [], 600, "9:16")
    assert spans(kept) == [(100, 400), (400, 403.33)]  # Short: sem encontro (abrir em cutscene espanta), só uma pitada da vitória
    assert spans(montage.cutscenes([meet, play], ["encontro"], 600, "9:16")[0])[0] == (66, 76)  # pedido: entra
    assert spans(montage.cutscenes([meet, play, win], ["encontro", "vitoria"], 600, "16:9")[0]) == [(46, 76), (100, 400), (400, 420)]
    assert spans(montage.cutscenes([meet, play, other], ["todas"], 600, "16:9")[0]) == spans([meet, play, other])
    assert spans(montage.cutscenes([meet, play], ["nenhuma"], 600, "16:9")[0]) == spans([play])


def test_surra_sai_e_golpe_solto_fica():
    hit = lambda t, loss: {"tipo": "golpe sofrido", "em": float(t), "perda": loss}
    assert rules.forbidden([hit(10, 0.2), hit(40, 0.3)], {"surra"}) == []
    (low, high, kind), = rules.forbidden([hit(10, 0.1), hit(13, 0.1), hit(16, 0.1)], {"surra"})
    assert (round(low, 1), round(high, 1), kind) == (9.2, 17.2, "surra")
    assert rules.forbidden([hit(10, 0.5)], {"surra"}) and len(rules.forbidden([hit(10, 0.1)], {"golpe sofrido"})) == 1
    assert rules.wanted("", "quero a luta completa, sem os trechos em que tomo muito dano") == set()


def test_leitura_que_treme_nao_e_golpe_e_vigor_enche_sozinho():
    rng = np.random.default_rng(1)
    shaky = [(i / 8, float(v)) for i, v in enumerate(rng.choice([0.87, 0.92, 0.98], 800))]
    assert health.events(shaky)["golpes"] == []
    life = [(i / 8, 1.0 if i < 100 else 0.7 if i < 300 else 0.4) for i in range(400)]
    power = [(i / 8, 1.0 if i % 100 < 40 else 0.3 + (i % 100 - 40) / 80) for i in range(400)]
    assert health.refills(life) == (2, 0.0) and health.events(life)["perdas"] == [0.3, 0.3]
    count, ratio = health.refills(power)
    assert count >= 3 and ratio >= 0.7


def test_acha_a_vida_quando_a_ia_aponta_o_vigor(tmp_path):
    """Duas barras coladas, como no Onimusha: a vida (amarela, em cima) e o vigor (vermelho), que gasta e enche."""
    video = tmp_path / "v.mp4"
    frames = []
    for i in range(60 * 8):
        t, image = i / 8, np.full((360, 640, 3), 30, np.uint8)
        image[320:328, 60:60 + (180 if t < 30 else 110)] = (220, 170, 40)
        image[331:336, 60:60 + int(180 * min(1.0, 0.3 + (t % 10) / 7))] = (210, 40, 20)
        frames.append(image)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "640x360", "-r", "8", "-i", "-",
                    "-crf", "12", str(video)], input=np.array(frames).tobytes(), check=True)
    stamina = {"x": 60 / 640, "y": 331 / 360, "w": 180 / 640, "h": 5 / 360, "v": 1}
    (tmp_path / "barra.json").write_text(json.dumps(stamina))  # guardada errada por uma versão antiga
    box = rules.find_bar(video, tmp_path, [(0.0, 60.0)], [])
    assert box["y"] + box["h"] < 331 / 360
    assert [round(t) for t in health.events(health.measure_fill(video, 0, 60, box))["golpes"]] == [30]


def test_material_de_cada_short():
    one = Candidate("a", 0.0, 240.0, 1.0, ["p"] * 120, frame_times=[t * 2.0 for t in range(120)])
    first, second = pipeline.share([one], 2, 45)
    assert (first[0].start, first[0].end, second[0].start, second[0].end) == (0, 120, 120, 240) and len(first[0].previews) == 60
    tagged = [Candidate("a", 0, 100, 1, [], short=2), Candidate("b", 200, 300, 1, [], short=1), Candidate("c", 300, 320, 1, [])]
    assert [[c.id for c in g] for g in pipeline.share(tagged, 2, 45)] == [["b"], ["a"]]
    tiny = [Candidate("a", 0, 30, 1, [], short=1), Candidate("b", 40, 100, 1, [], short=2)]
    assert [c.id for c in pipeline.share(tiny, 2, 45)[0]] == ["a", "b"]  # 30 s não enchem 45: entra o vizinho
    assert pipeline._margin({"start": 0, "end": 50}, [{"start": 0, "end": 50}], 45) == 20
    assert pipeline._margin({"start": 0, "end": 50}, [{"start": 0, "end": 50}], 0) == 0


def test_camera_lenta_no_golpe_mais_forte():
    clean = [item(0, 20), item(30, 50)]
    hits = [{"em": 10.0, "forca": 2}, {"em": 12.0, "forca": 3}, {"em": 48.0, "forca": 3}, {"em": 99.0, "forca": 3}]
    result = montage.effects(clean, hits, "9:16")
    assert [(i["effect"], i["impact"]) for i in result] == [("zoom", 12.0), ("lenta", 48.0)]  # a do final ganha
    assert [i["effect"] for i in montage.effects(clean, hits, "9:16", "nao", False)] == ["", ""]
    assert effects.sections({**item(0, 20), "effect": "lenta", "impact": 25.0}) == []  # o golpe ficou fora do trecho


@pytest.mark.parametrize("aspect, size", [("16:9", "2560,1440"), ("9:16", "1440,2560")])
def test_exporta_com_camera_lenta(tmp_path, aspect, size):
    from highlights.export.ffmpeg import export_cuts
    from highlights.export.transitions import _probe, make_preview
    from highlights.models import Cut
    video = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30", "-f", "lavfi", "-i",
                    "sine=f=300", "-t", "8", str(video)], check=True)
    look = {"start": 1.0, "end": 7.0, "impact": 4.0, "effect": "lenta"}
    clip, = export_cuts(video, [Cut(start=1.0, end=7.0, score=1.0)], tmp_path / "c", aspect, looks=[look],
                        shorts={"layout": "jogo", "follow": False, "subtitles": False, "punch": False})
    streams = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration,width,height,pix_fmt",
                                         "-of", "json", str(clip)], capture_output=True, text=True).stdout)["streams"]
    expected = 6 + effects.extra(look)
    assert expected > 7.5 and all(abs(float(s["duration"]) - expected) < 0.15 for s in streams) and len(streams) == 2
    assert f"{streams[0]['width']},{streams[0]['height']}" == size and streams[0]["pix_fmt"] == "yuv420p"
    if aspect == "16:9":
        assert abs(_probe(make_preview(video, 1.0, 7.0, tmp_path / "p.mp4", look))[0] - expected) < 0.2


@pytest.mark.parametrize("transition", ["zoom", "flash", "chicote", "fade", "fade_preto", "deslizar", "corte"])
def test_juntar_nunca_muda_o_formato_de_cor(tmp_path, transition):
    """As transições deixavam o vídeo final em 4:4:4, que muito aparelho não toca."""
    from highlights.export.transitions import join_with_transitions, recompresses
    clips = []
    for number in range(2):
        clips.append(tmp_path / f"{number}.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=60", "-f", "lavfi", "-i", "sine",
                        "-t", "2", "-pix_fmt", "yuv420p", str(clips[-1])], check=True)
    final = join_with_transitions(clips, ["corte", transition], tmp_path / "final.mp4")
    look = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=pix_fmt,width,r_frame_rate",
                           "-of", "csv=p=0", str(final)], capture_output=True, text=True).stdout.strip()
    assert look == "320,yuv420p,60/1" and recompresses(["corte", transition]) == (transition != "corte")


def test_pedido_de_camera_lenta_pega_todos_os_golpes_fortes():
    from highlights.montage import effects
    clean = [{"id": str(n), "start": n * 10.0, "end": n * 10.0 + 9, "kind": ""} for n in range(5)]
    hits = [{"em": n * 10.0 + 4, "forca": 3} for n in range(5)]
    assert sum(i["effect"] == "lenta" for i in effects(clean, hits, "9:16", "sim")) >= 2
    assert sum(i["effect"] == "lenta" for i in effects(clean, hits, "9:16", "")) == 1
