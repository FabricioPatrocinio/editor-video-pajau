"""Menu que passa rápido (roda de itens, inventário, mapa por cima do jogo): a IA aponta UMA vez onde ele está numa foto,
e o PC procura a mesma imagem quadro a quadro nos trechos escolhidos. A roda de itens fica 1 a 2 s na tela; com uma foto
por segundo ela escapa, quadro a quadro não. Medido numa gravação: onde tem a roda, semelhança 0,6 a 0,85; sem ela, até 0,33."""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

SIZE = (64, 96)  # largura e altura da caixa reduzida: o desenho do menu, não os detalhes
FPS = 6
SAME = 0.6


def _box(example: dict) -> tuple[float, float, float, float] | None:
    try:
        x, y, w, h = (float(example[k]) for k in ("x", "y", "w", "h"))
    except (KeyError, TypeError, ValueError):
        return None
    x, y = max(0.0, min(0.95, x)), max(0.0, min(0.95, y))
    w, h = min(w, 1 - x), min(h, 1 - y)
    return (x, y, w, h) if w >= 0.05 and h >= 0.05 else None


def _frames(video: str | Path, start: float, length: float, box, fps: float) -> np.ndarray:
    x, y, w, h = box
    width, height = SIZE
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.2f}", "-i", str(video), "-t", f"{length:.2f}", "-an",
                          "-vf", f"fps={fps},crop=iw*{w:.4f}:ih*{h:.4f}:iw*{x:.4f}:ih*{y:.4f},scale={width}:{height},format=gray",
                          "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, height, width).astype(np.float32)


def _alike(template: np.ndarray, frames: np.ndarray) -> np.ndarray:
    a = template - template.mean()
    b = frames - frames.mean(axis=(1, 2), keepdims=True)
    return (b * a).sum(axis=(1, 2)) / (np.sqrt((a * a).sum() * (b * b).sum(axis=(1, 2))) + 1e-6)


def find(video: str | Path, example: dict, ranges: list[tuple[float, float]], pad: float = 0.3) -> list[tuple[float, float]]:
    """Onde o menu do exemplo ({"em", "x", "y", "w", "h"}, em frações da tela) aparece dentro de `ranges`."""
    box = _box(example)
    if not box or not float(example.get("em") or 0):
        return []
    template = _frames(video, float(example["em"]), 0.2, box, 5)
    if not len(template) or template[0].std() < 8:  # caixa lisa: não dá para reconhecer nada
        return []
    found = []
    for low, high in ranges:
        frames = _frames(video, low, high - low, box, FPS)
        times = [low + i / FPS for i, score in enumerate(_alike(template[0], frames)) if score >= SAME] if len(frames) else []
        for t in times:
            if found and t - found[-1][1] <= 0.5:
                found[-1] = (found[-1][0], t)
            else:
                found.append((t, t))
    return [(round(max(0.0, a - pad), 2), round(b + 1 / FPS + pad, 2)) for a, b in found]
