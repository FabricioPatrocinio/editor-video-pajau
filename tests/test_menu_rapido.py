"""Menu que passa rápido (#42): a IA aponta um, o PC acha todos quadro a quadro."""
import subprocess

from highlights.analysis import overlay


def _video(tmp_path):
    video = tmp_path / "v.mp4"
    # jogo em movimento; um "menu" (xadrez fixo) por cima de 2 a 3,5 s e de novo de 7 a 7,8 s
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30", "-f", "lavfi",
                    "-i", "color=c=black:size=160x160:rate=30,drawgrid=w=40:h=40:t=12:c=white",
                    "-filter_complex", "[0][1]overlay=200:60:enable='between(t,2,3.5)+between(t,7,7.8)'",
                    "-t", "10", str(video)], check=True)
    return video


def test_acha_o_menu_onde_ele_passa_rapido(tmp_path):
    video = _video(tmp_path)
    example = {"em": 2.5, "x": 200 / 640, "y": 60 / 360, "w": 160 / 640, "h": 160 / 360}
    found = overlay.find(video, example, [(0.0, 10.0)])
    assert len(found) == 2
    (a, b), (c, d) = found
    assert 1.5 <= a <= 2.0 and 3.5 <= b <= 4.0 and 6.5 <= c <= 7.0 and 7.8 <= d <= 8.3


def test_sem_menu_ou_caixa_torta_nao_corta_nada(tmp_path):
    video = _video(tmp_path)
    assert overlay.find(video, {"em": 0, "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}, [(0.0, 10.0)]) == []
    assert overlay.find(video, {"em": 2.5, "x": 0.1, "y": 0.1, "w": 0.01, "h": 0.2}, [(0.0, 10.0)]) == []
