"""Picos de som viram fotos extras no mapa ("SOM ALTO"); o resto da live continua no mapa normal."""
import json
import subprocess
from pathlib import Path

import numpy as np

from highlights import pipeline
from highlights.analysis.audio import loud_moments


def test_picos_respeitam_a_distancia_e_ignoram_o_quieto():
    rms = np.full(200, 0.1, dtype=np.float32)
    zscore = np.zeros(200, dtype=np.float32)
    zscore[[50, 55, 120]] = [5.0, 4.0, 3.0]  # 55 está perto demais do 50
    rms[[50, 55, 120]] = 0.5
    zscore[170] = 6.0
    rms[170] = 0.01  # pulo relativo num trecho quase mudo: não é momento alto
    assert loud_moments(rms, zscore, most=10) == [50.0, 120.0]
    assert loud_moments(rms, zscore, most=1) == [50.0]


def test_mapa_ganha_foto_no_estouro_de_som(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    video = tmp_path / "live.mp4"
    # 2 min de som baixo com um estouro alto aos 70 s
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10", "-f", "lavfi",
                    "-i", "aevalsrc='0.02*sin(2*PI*220*t)+if(between(t,70,71.5),0.9*sin(2*PI*440*t),0)':s=16000",
                    "-t", "120", "-shortest", str(video)], check=True)
    output = Path("output") / "live"
    output.mkdir(parents=True)
    photos = pipeline._loud_photos(video, output, 120.0, 20.0)
    assert [round(t) for t, _, _ in photos] == [70] and photos[0][2] == "SOM ALTO" and photos[0][1].exists()
    assert json.loads((output / "picos.json").read_text())  # da próxima vez não mede de novo
    assert (Path("cache") / "live" / "mono.wav").exists()  # a transcrição reaproveita o mesmo áudio


def test_sem_som_o_mapa_segue_normal(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    video = tmp_path / "live.mp4"
    video.write_bytes(b"nao e video")
    monkeypatch.setattr(pipeline, "problem", lambda *a, **k: None)
    assert pipeline._loud_photos(video, tmp_path / "out", 600.0, 20.0) == []
