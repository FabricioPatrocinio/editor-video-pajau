import subprocess

import numpy as np

from highlights.analysis import camera
from highlights.analysis.camera import detect_camera


def _video(path, overlay_filter=""):
    """Vídeo de 'jogo' mexendo o tempo todo, com um retângulo fixo por cima (ou nada)."""
    command = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=4"]
    if overlay_filter:
        command += ["-f", "lavfi", "-i", "color=c=0x303845:s=160x90:r=4", "-filter_complex", overlay_filter]
    subprocess.run(command + ["-t", "30", str(path)], check=True)
    return path


def test_acha_a_facecam_no_canto(tmp_path):
    video = _video(tmp_path / "cam.mp4", "[1:v]drawbox=x='55+8*sin(t)':y=20:w=50:h=60:color=0xd9a07a:t=fill[c];"
                                          "[0:v][c]overlay=480:270")
    box = detect_camera(video)
    assert box and abs(box["x"] - 0.75) < 0.03 and abs(box["y"] - 0.75) < 0.03 and abs(box["w"] - 0.25) < 0.03


def test_sem_camera_ou_so_minimapa_nao_inventa(tmp_path):
    assert detect_camera(_video(tmp_path / "jogo.mp4")) is None
    minimap = _video(tmp_path / "mapa.mp4", "[1:v]drawgrid=w=20:h=20:color=0x88ff88[m];[0:v][m]overlay=470:10")
    assert detect_camera(minimap) is None


def test_camera_sem_moldura_nitida_e_fotos_repetidas():
    """O quarto fica parado, o jogo muda: basta isso, mesmo com a borda da câmera misturada ao jogo."""
    random = np.random.default_rng(1)
    frames = random.uniform(0, 255, (20, 180, 320, 3)).astype(np.float32)
    assert camera.find_still_camera(frames) is None
    frames[:, 136:172, 266:314] = (200, 150, 125)  # tom de pele, parado
    box = camera.find_still_camera(frames)
    assert abs(box["x"] * 320 - 266) <= 2 and abs(box["y"] * 180 - 136) <= 2 and abs(box["w"] * 320 - 48) <= 4
    assert camera._moving(np.concatenate([frames, np.repeat(frames[-1:], 15, axis=0)])).sum() == 20


def _room():
    """Um "quarto" com pessoa: parede em degradê, porta e tom de pele."""
    room = np.zeros((36, 48, 3), np.float32)
    room[:] = np.linspace(60, 200, 48)[None, :, None] * np.array([0.8, 0.95, 1.0])
    room[14:, 14:34] = (205, 150, 120)
    room[:, 42:] = (110, 60, 30)
    return room


def _game(random, count):
    """Cenas que mudam o tempo todo, com manchas grandes como as de um jogo (e não chiado)."""
    from PIL import Image
    small = random.uniform(0, 255, (count, 9, 16, 3)).astype(np.uint8)
    return np.array([np.asarray(Image.fromarray(f).resize((320, 180), Image.BICUBIC)) for f in small], dtype=np.float32)


def test_live_longa_com_camera_so_em_partes_e_em_dois_lugares():
    """Começa sem câmera, ela liga num canto, tem pausa parada, volta em outro canto e some no fim."""
    random = np.random.default_rng(2)
    frames = _game(random, 120)
    noise = lambda n: _room() + random.normal(0, 6, (n, 36, 48, 3))
    frames[30:55, 136:172, 266:314] = noise(25)
    frames[55:70] = 40
    frames[70:90, 10:46, 8:56] = noise(20)
    found = camera.find_cameras(frames, np.arange(120.0))
    places = sorted((round(c["x"] * 320), round(c["y"] * 180)) for c in found)
    assert len(found) == 2 and abs(places[0][0] - 8) <= 8 and abs(places[1][0] - 266) <= 3
    right = next(c for c in found if c["x"] > 0.5)
    inside = [t for t in right["vista"] if 30 <= t <= 54]
    assert len(inside) >= 23 and len(right["vista"]) - len(inside) <= 2
    assert camera.find_cameras(_game(random, 40), np.arange(40.0)) == []


def test_troca_rapida_nao_faz_o_layout_piscar():
    assert camera._steady([0] * 10 + [-1] * 3 + [0] * 10, 7) == [0] * 23      # mão na frente da câmera
    assert camera._steady([-1] * 10 + [0] * 10, 7) == [-1] * 10 + [0] * 10
    assert camera._steady([0], 7) == [0] and camera._steady([], 7) == []


def test_percebe_quando_a_camera_some(tmp_path):
    """A linha do tempo acerta a hora em que a câmera liga, e o filtro com trecho longo é aceito pelo FFmpeg."""
    from PIL import Image
    from highlights.export.shorts import DEFAULTS, vertical_graph
    room, video = tmp_path / "quarto.png", tmp_path / "some.mp4"
    Image.fromarray(_room().astype(np.uint8)).resize((160, 90)).save(room)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "mandelbrot=size=640x360:rate=10", "-loop", "1", "-i",
                    str(room), "-filter_complex", "[0:v][1:v]overlay=480:270:enable='gte(t,5)'", "-t", "20", str(video)], check=True)
    place = np.asarray(Image.open(room).convert("L").resize(camera.REGION)).tolist()
    box = {"x": 0.75, "y": 0.75, "w": 0.25, "h": 0.25, "lugar": [place], "vista": [6.0]}
    parts = camera.timeline(video, [box], 2, 12)
    assert [p[2] for p in parts] == [None, 0] and abs(parts[0][1] - 3) <= 0.8 and parts[-1][1] == 10
    track = [(float(t), 0.3 + 0.4 * (t % 2)) for t in range(150)]  # trecho longo: antes passava do limite do FFmpeg
    graph = vertical_graph(640, 360, {**DEFAULTS, "layout": "camera"}, 0.5, track,
                           [(a, b, None if i is None else box) for a, b, i in parts])
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "2", "-t", "1", "-i", str(video), "-filter_complex", graph,
                    "-map", "[v]", "-frames:v", "2", str(tmp_path / "ok%d.jpg")], check=True)


def test_texto_do_jogo_no_canto_nao_vira_camera():
    """Quem deixa "câmera" marcado sem ter webcam: o texto da missão fica fixo, mas o jogo escuro mexe por trás."""
    random = np.random.default_rng(3)
    frames = _game(random, 40)
    letters = random.uniform(0, 1, (36, 48)) > 0.7
    corner = frames[:, 0:36, 0:48] * 0.35 + np.array([50, 30, 15])  # canto escuro e quente, ainda mexendo
    corner[:, letters] = (215, 180, 120)                            # letras douradas paradas
    frames[:, 0:36, 0:48] = corner
    assert camera.find_cameras(frames, np.arange(40.0)) == []
