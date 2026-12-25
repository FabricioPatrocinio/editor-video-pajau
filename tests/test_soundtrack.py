"""Música de fundo num corte pronto: baixa, sem recomprimir a imagem, com crédito e anotada na ficha."""
import json
import subprocess

import pytest

from highlights import ficha
from highlights.export import soundtrack


def make(path, *args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args, str(path)], check=True)
    return path


@pytest.fixture
def cut(tmp_path):
    video = make(tmp_path / "video-final-1.mp4", "-f", "lavfi", "-i", "testsrc=s=160x284:r=30:d=12", "-f", "lavfi", "-i",
                 "sine=f=300:d=12", "-af", "volume=-6dB", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest")
    # 20 s baixinho e depois forte: a "entrada" da música está nos 20 s.
    track = make(tmp_path / "faixa.mp3", "-f", "lavfi", "-i", "sine=f=2000:d=60", "-af", "volume='if(lt(t,20),0.05,1)':eval=frame")
    (tmp_path / "resultado.json").write_text(json.dumps({"video": str(video)}), encoding="utf-8")
    ficha.save(tmp_path, {"versao": "x"})
    return tmp_path, video, track


def packets(video):
    return subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-map", "0:v", "-c", "copy", "-f", "md5", "-"],
                          capture_output=True, text=True).stdout


def band(video, freq):
    out = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(video), "-vn", "-ss", "3", "-t", "6", "-af",
                          f"bandpass=f={freq}:w=80,bandpass=f={freq}:w=80,volumedetect", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return float(out.split("mean_volume:")[1].split("dB")[0])


def test_acha_onde_a_musica_entra(cut):
    assert abs(soundtrack.strongest_entry(cut[2], 12) - 20) < 0.5


def test_poe_a_musica_baixa_sem_mexer_na_imagem(cut):
    folder, video, track = cut
    before = video.read_bytes()
    out = soundtrack.add(folder, track, "Song: X | https://ncs.io/x", name="X")
    assert out != video and video.read_bytes() == before and packets(out) == packets(video)
    assert band(video, 2000) < band(out, 2000) < band(out, 300) - 5  # entrou, e o jogo continua na frente
    result = json.loads((folder / "resultado.json").read_text(encoding="utf-8"))
    assert result["video"] == str(out) and ficha.load(folder)["musica"]["faixa"] == "X" and ficha.load(folder)["versao"] == "x"
    text = soundtrack.with_credit("Descrição", result)
    assert text.endswith("https://ncs.io/x") and soundtrack.with_credit(text, result) == text
    assert soundtrack.add(folder, track, "c") == out  # refazer parte do vídeo limpo, não soma música


def test_recusa_sem_credito_e_corte_ja_enviado(cut):
    folder, video, track = cut
    with pytest.raises(ValueError):
        soundtrack.add(folder, track, " ")
    (folder / "resultado.json").write_text(json.dumps({"video": str(video), "youtube": {"id": "abc"}}), encoding="utf-8")
    with pytest.raises(RuntimeError):
        soundtrack.add(folder, track, "c")
