"""Picos de som viram fotos extras no mapa ("SOM ALTO"); o resto da live continua no mapa normal."""
import json
import subprocess
from pathlib import Path

import numpy as np

from highlights import pipeline
from highlights.analysis.audio import hot_blocks, loud_moments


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
    # 2 min de som baixo com um estouro alto aos 72 s
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10", "-f", "lavfi",
                    "-i", "aevalsrc='0.02*sin(2*PI*220*t)+if(between(t,72,73.5),0.9*sin(2*PI*440*t),0)':s=16000",
                    "-t", "120", "-shortest", str(video)], check=True)
    output = Path("output") / "live"
    output.mkdir(parents=True)
    photos = pipeline._loud_photos(video, output, 120.0, list(range(0, 121, 20)))
    assert [round(t) for t, _, _ in photos] == [72] and photos[0][2] == "SOM ALTO" and photos[0][1].exists()
    assert json.loads((output / "picos.json").read_text())  # da próxima vez não mede de novo
    assert (Path("cache") / "live" / "mono.wav").exists()  # a transcrição reaproveita o mesmo áudio
    (output / "picos.json").unlink()
    # gravação curta: o mapa tem foto a cada 5 s, e o pico (72 s) não pode sumir por estar perto de uma delas
    assert [round(t) for t, _, _ in pipeline._loud_photos(video, output, 120.0, list(range(0, 121, 5)))] == [72]


def test_sem_som_o_mapa_segue_normal(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    video = tmp_path / "live.mp4"
    video.write_bytes(b"nao e video")
    monkeypatch.setattr(pipeline, "problem", lambda *a, **k: None)
    assert pipeline._loud_photos(video, tmp_path / "out", 600.0, []) == []


def test_parte_quente_e_a_de_som_mais_forte_da_propria_live():
    rms = np.full(100, 0.01, dtype=np.float32)
    rms[40:60] = 0.5
    hot = hot_blocks(rms, share=0.2)
    assert hot.tolist() == [False] * 4 + [True, True] + [False] * 4
    assert hot_blocks(rms * 10, share=0.2).tolist() == hot.tolist()  # microfone mais alto não muda a conta


def _live(tmp_path):
    video = tmp_path / "live.mp4"
    # 6 min: som baixo, com luta (som forte) de 120 a 200 s; quadro-chave a cada 1 s
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10", "-f", "lavfi",
                    "-i", "aevalsrc='0.02*sin(2*PI*220*t)+if(between(t,120,200),0.6*sin(2*PI*440*t),0)':s=16000",
                    "-t", "360", "-g", "10", "-shortest", str(video)], check=True)
    return video


def test_arvore_olha_de_perto_onde_o_som_e_forte(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    video = _live(tmp_path)
    output = Path("output") / "live"
    output.mkdir(parents=True)
    frames = pipeline._map_frames(video, output, 360.0, 6.0)
    times = sorted(f[0] for f in frames)
    fight = [t for t in times if 120 <= t < 200]
    calm = [t for t in times if t < 110 or t >= 210]
    assert len(fight) >= 80 / 6  # de perto: pelo menos uma foto a cada 6 s na luta
    assert max(b - a for a, b in zip(times, times[1:])) <= 18 + 6  # nenhum trecho calmo fica sem foto (calmo + um passo)
    assert len(calm) < 250 / 6  # menos fotos que o mapa de antes no resto
    assert len(times) <= 360 / 6  # no total, não gasta mais


def test_arvore_desligada_volta_ao_mapa_de_antes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PAJAU_ARVORE", "0")
    video = _live(tmp_path)
    output = Path("output") / "live"
    output.mkdir(parents=True)
    times = [f[0] for f in pipeline._map_frames(video, output, 360.0, 20.0) if len(f) == 2]
    assert times == [float(t) for t in range(0, 360, 20)]
