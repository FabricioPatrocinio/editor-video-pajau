import subprocess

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
    import numpy as np
    from highlights.analysis.camera import _moving, find_still_camera
    random = np.random.default_rng(1)
    frames = random.uniform(0, 255, (20, 180, 320, 3)).astype(np.float32)
    assert find_still_camera(frames) is None
    frames[:, 136:172, 266:314] = (200, 150, 125)  # tom de pele, parado
    box = find_still_camera(frames)
    assert abs(box["x"] * 320 - 266) <= 2 and abs(box["y"] * 180 - 136) <= 2 and abs(box["w"] * 320 - 48) <= 4
    assert len(_moving(np.concatenate([frames, np.repeat(frames[-1:], 15, axis=0)]))) == 20
