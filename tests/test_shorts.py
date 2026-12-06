from highlights.ai.plan import _focus
from highlights.export.shorts import _ass_time, _chunks, camera_rect, vertical_graph


def test_recorte_segue_o_foco_sem_sair_da_imagem():
    assert "crop=1012:1800:0:0" in vertical_graph(3200, 1800, {"layout": "cheio"}, 0.0)
    assert "crop=1012:1800:2188:0" in vertical_graph(3200, 1800, {"layout": "cheio"}, 1.0)
    assert "crop=404:720:438:0" in vertical_graph(1280, 720, {"layout": "cheio"}, 0.5)


def test_camera_no_canto_certo():
    assert camera_rect(1920, 1080, "inferior direito", 25) == (1440, 810, 480, 270)
    assert camera_rect(1920, 1080, "superior esquerdo", 25) == (0, 0, 480, 270)
    assert "vstack" not in vertical_graph(1920, 1080, {"layout": "camera"}, 0.5)  # sem câmera: a cena inteira
    same = {"zoom": 85}  # e com o zoom que a pessoa escolheu, não o da cena inteira
    assert vertical_graph(1920, 1080, {"layout": "camera", **same}, 0.5) == vertical_graph(1920, 1080, {"layout": "jogo", **same}, 0.5)


def test_legenda_quebra_na_pontuacao_e_em_blocos_curtos():
    words = [(0.0, 0.2, "Nós,"), (0.2, 0.4, "né?"), (0.4, 0.6, "Só"), (0.6, 0.8, "falamos"), (0.8, 1.0, "a"),
             (1.0, 1.2, "língua")]
    assert [[w[2] for w in c] for c in _chunks(words)] == [["Nós,"], ["né?"], ["Só", "falamos", "a"], ["língua"]]
    assert _ass_time(3725.5) == "1:02:05.50"


def test_foco_da_ia_sempre_entre_0_e_1():
    assert _focus(1.7) == 1.0 and _focus(-2) == 0.0 and _focus(None) == 0.5 and _focus("0.3") == 0.3


def test_gancho_no_topo_so_nos_3_primeiros_segundos(tmp_path):
    from highlights.export.shorts import subtitles_ass
    text = subtitles_ass([], tmp_path / "a.ass", hook="ele não esperava isso").read_text(encoding="utf-8")
    hook = [line for line in text.splitlines() if ",Gancho," in line and line.startswith("Dialogue")]
    assert len(hook) == 1 and "0:00:00.00,0:00:03.00" in hook[0] and "ISSO" in hook[0]
    assert not [l for l in subtitles_ass([], tmp_path / "b.ass", hook="  ").read_text().splitlines() if l.startswith("Dialogue")]


def test_zoom_entra_no_pico_de_volume(tmp_path):
    import subprocess
    from highlights.export.shorts import punch_filter, reaction_peaks
    video = tmp_path / "grito.mp4"
    # 4 s de fala baixa, um "grito" de 0,5 s e mais 4 s baixos.
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10", "-f", "lavfi",
                    "-i", "sine=f=300:d=9", "-filter_complex",
                    "[1:a]volume='if(between(t,4,4.5),1,0.03)':eval=frame[a]", "-map", "0:v", "-map", "[a]", "-t", "9",
                    str(video)], check=True)
    peaks = reaction_peaks(video, 0, 9)
    assert len(peaks) == 1 and 3.9 <= peaks[0] <= 4.6 and isinstance(peaks[0], float)
    assert punch_filter([]) == "" and "eval=frame" in punch_filter(peaks)


def test_recorte_do_jogo_nao_repete_a_camera():
    from highlights.export.shorts import DEFAULTS
    graph = lambda x: vertical_graph(1280, 720, {**DEFAULTS, "layout": "camera", "camera_height": 42}, 1.0 if x > 0.5 else 0.0,
                                     timeline=[(0.0, 9.0, {"x": x, "y": 0.75, "w": 0.15, "h": 0.2})])
    width = int(graph(0.83).split("[g]crop=")[1].split(":")[0])
    assert f"crop={width}:720:{int(0.83 * 1280) - width}:0" in graph(0.83) and f"crop={width}:720:205:0" in graph(0.01)
