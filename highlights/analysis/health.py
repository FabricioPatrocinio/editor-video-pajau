"""Barra de vida do jogador: o PC mede, quadro a quadro, quanto dela está cheia.

Barra caindo = golpe sofrido. Barra zerada = morte. É isso que faz o "Ignorar golpes sofridos / mortes"
valer de verdade, sem depender da IA enxergar um golpe de meio segundo numa foto.
A IA só diz uma vez onde a barra fica na tela (locate_bar); a medição é toda local.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np

FPS = 4
SAMPLE_W, SAMPLE_H = 240, 12


def measure_fill(video: str | Path, start: float, end: float, box: dict) -> list[tuple[float, float]]:
    """(segundo na live, quanto da barra está cheia de 0 a 1), 4 vezes por segundo."""
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    crop = (f"crop=iw*{box['w']:.4f}:ih*{box['h']:.4f}:iw*{box['x']:.4f}:ih*{box['y']:.4f},"
            f"scale={SAMPLE_W}:{SAMPLE_H},fps={FPS}")
    raw = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{max(0.0, start):.2f}", "-t", f"{end - start:.2f}",
                          "-i", str(video), "-an", "-vf", crop, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True).stdout
    size = SAMPLE_W * SAMPLE_H * 3
    return fill_series(np.frombuffer(raw[: len(raw) // size * size], np.uint8).reshape(-1, SAMPLE_H, SAMPLE_W, 3), start)


def fill_series(frames: np.ndarray, start: float) -> list[tuple[float, float]]:
    """Quanto da barra está cheia em cada quadro recortado dela."""
    if not len(frames):
        return []
    rgb = frames.astype(np.float32)
    # A parte cheia é colorida e clara; a vazia é escura. "Cheio" por coluna = maioria das linhas acesas.
    bright = rgb.max(axis=3)
    saturated = bright - rgb.min(axis=3)
    lit = ((bright > 110) & (saturated > 45)).mean(axis=1) > 0.5          # (quadros, colunas)
    # Fecha falhinhas da textura da barra (uma coluna mais escura no meio não é "fim da vida").
    lit = np.apply_along_axis(lambda row: np.convolve(row, np.ones(5), mode="same") >= 3, 1, lit.astype(float))
    usual = lit.mean(axis=0) > 0.5
    if not usual.any():
        return [(start + i / FPS, 0.0) for i in range(len(lit))]
    first = int(np.argmax(usual))                                           # onde a barra começa (quase sempre acesa)
    run = lit[:, first:].cumprod(axis=1).sum(axis=1)                        # cheio contínuo a partir da esquerda
    full = max(1, int(run.max()))                                           # maior comprimento visto = vida cheia
    return [(start + i / FPS, float(f)) for i, f in enumerate(run / full)]


def events(series: list[tuple[float, float]], drop: float = 0.03) -> dict:
    """Golpes sofridos (a vida cai e fica mais baixa) e mortes (a vida, já baixa, zera).

    Barra que some de repente (tela preta, golpe especial, menu) NÃO é morte: vida não despenca de 90%
    para zero num instante. Só conta golpe entre duas leituras com a barra visível."""
    hits: list[float] = []
    deaths: list[float] = []
    visible = [(t, f) for t, f in series if f > 0.02]
    for (t0, f0), (t1, f1), (t2, f2) in zip(visible, visible[1:], visible[2:]):
        # Queda que se mantém na leitura seguinte (não é tremida de um quadro), entre leituras próximas.
        if t2 - t0 <= 1.5 and f0 - f1 >= drop and f0 - f2 >= drop and (not hits or t1 - hits[-1] > 1.0):
            hits.append(round(t1, 2))
    last, gone_at = None, None
    for t, f in series:
        if f <= 0.02:
            if last is not None and gone_at is None:
                gone_at = t
                if last < 0.25 and (not deaths or t - deaths[-1] > 5):
                    deaths.append(round(t, 2))  # a vida já estava baixa e zerou
            continue
        # A barra sumiu um tempo e voltou cheia, estando antes pela metade ou menos: morreu e renasceu.
        if gone_at is not None and t - gone_at >= 2 and f >= 0.95 and last is not None and last <= 0.6 \
                and (not deaths or gone_at - deaths[-1] > 5):
            deaths.append(round(gone_at, 2))
        last, gone_at = f, None
    return {"golpes": hits, "mortes": sorted(deaths)}


def black_ranges(video: str | Path, start: float, end: float) -> list[list[float]]:
    """Telas pretas (loading, transição) no trecho, pelo detector do próprio FFmpeg."""
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    log = subprocess.run([ffmpeg, "-v", "info", "-ss", f"{max(0.0, start):.2f}", "-t", f"{end - start:.2f}",
                          "-i", str(video), "-an", "-vf", "scale=320:-2,blackdetect=d=0.4:pix_th=0.08",
                          "-f", "null", "-"], capture_output=True, text=True).stderr
    ranges = []
    for line in log.splitlines():
        if "black_start:" in line:
            parts = dict(p.split(":") for p in line.split() if p.startswith(("black_start:", "black_end:")))
            ranges.append([round(start + float(parts["black_start"]), 2), round(start + float(parts["black_end"]), 2)])
    return ranges


def cached_bar(folder: Path) -> dict | None:
    try:
        data = json.loads((folder / "barra.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if data.get("w") else None


def refine_box(video: str | Path, times: list[float], box: dict) -> dict | None:
    """A caixa da IA costuma vir um pouco torta: procura, em volta dela, a faixa colorida que é a barra."""
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    pad_x, pad_y = box["w"] * 0.25, max(box["h"] * 1.5, 0.01)
    area = {"x": max(0.0, box["x"] - pad_x), "y": max(0.0, box["y"] - pad_y),
            "w": min(1.0, box["w"] + 2 * pad_x), "h": min(1.0, box["h"] + 2 * pad_y)}
    width, height = 480, max(24, int(480 * area["h"] / area["w"] * 16 / 9))
    frames = []
    for moment in times:
        raw = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{moment:.2f}", "-i", str(video), "-frames:v", "1",
                              "-vf", f"crop=iw*{area['w']:.4f}:ih*{area['h']:.4f}:iw*{area['x']:.4f}:ih*{area['y']:.4f},"
                                     f"scale={width}:{height}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True).stdout
        if len(raw) == width * height * 3:
            frames.append(np.frombuffer(raw, np.uint8).reshape(height, width, 3).astype(np.float32))
    if not frames:
        return None
    rgb = np.array(frames)
    lit = ((rgb.max(axis=3) > 110) & (rgb.max(axis=3) - rgb.min(axis=3) > 45)).mean(axis=0)  # (linhas, colunas)
    rows = lit.mean(axis=1)
    if rows.max() < 0.15:
        return None
    strong = np.where(rows >= rows.max() * 0.6)[0]
    # A barra é a faixa contínua de linhas mais coloridas.
    top = bottom = int(np.argmax(rows))
    while top - 1 in strong:
        top -= 1
    while bottom + 1 in strong:
        bottom += 1
    colored = lit[top:bottom + 1].mean(axis=0) > 0.3
    # A barra é o maior trecho contínuo (tolerando falhinhas de até 3 colunas); ícones vizinhos ficam de fora.
    best, run_start, gap = (0, 0), None, 0
    for column, on in enumerate(list(colored) + [False] * 4):
        if on:
            run_start = column if run_start is None else run_start
            gap, end = 0, column
            if end - run_start > best[1] - best[0]:
                best = (run_start, end)
        elif run_start is not None:
            gap += 1
            if gap > 3:
                run_start, gap = None, 0
    left, right = best
    if right - left < width * 0.1:
        return None
    return {"x": area["x"] + area["w"] * left / width, "y": area["y"] + area["h"] * top / height,
            "w": area["w"] * (right - left + 1) / width, "h": area["h"] * (bottom - top + 1) / height}
