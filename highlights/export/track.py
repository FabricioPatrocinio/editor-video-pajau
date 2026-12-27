"""Câmera inteligente do Short (#46): entre as fotos que a IA marcou, o PC segue jogador e alvo quadro a quadro.

A IA marca poucas fotos (uma a cada 1,5 a 3 s) e um dash ou golpe largo acontece entre duas. Aqui cada caixa é
procurada nos quadros seguintes (e, a partir da foto seguinte, nos anteriores) pela semelhança da imagem, a 10 por
segundo e em vídeo pequeno, sem dependência nova. Fica a caixa mais parecida das duas direções; se nenhuma se parece o
bastante, o quadro fica "incerto", e só ali a câmera abre para a cena inteira.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np

FPS = 10
SIZE = (320, 180)
LOST = 0.4   # semelhança abaixo disso: perdeu o alvo
LEARN = 0.6  # acima disso, a aparência nova entra um pouco no modelo (o personagem gira, a luz muda)


def frames(video: str | Path, start: float, end: float) -> np.ndarray:
    """Quadros pequenos em cinza, FPS por segundo, do trecho."""
    width, height = SIZE
    raw = subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-v", "error", "-ss", f"{max(0.0, start):.2f}", "-t",
                          f"{end - start:.2f}", "-i", str(video), "-an", "-vf",
                          f"fps={FPS},scale={width}:{height},format=gray", "-f", "rawvideo", "-"],
                         capture_output=True).stdout
    size = width * height
    return np.frombuffer(raw[: len(raw) // size * size], np.uint8).reshape(-1, height, width).astype(np.float32)


def _pixels(box: dict) -> tuple[int, int, int, int]:
    width, height = SIZE
    w, h = max(8, int(round(box["w"] * width))), max(8, int(round(box["h"] * height)))
    x = int(round(min(max(0.0, box["x"]), 1 - w / width) * width))
    y = int(round(min(max(0.0, box["y"]), 1 - h / height) * height))
    return x, y, w, h


def _ncc(template: np.ndarray, area: np.ndarray, step: int) -> tuple[float, int, int]:
    """O melhor lugar do modelo dentro da área (semelhança, x, y no recorte)."""
    h, w = template.shape
    if area.shape[0] < h or area.shape[1] < w:
        return -1.0, 0, 0
    windows = np.lib.stride_tricks.sliding_window_view(area, (h, w))[::step, ::step]
    a = template - template.mean()
    b = windows - windows.mean(axis=(2, 3), keepdims=True)
    score = np.einsum("pqhw,hw->pq", b, a) / (np.sqrt((a * a).sum() * (b * b).sum(axis=(2, 3))) + 1e-6)
    p, q = np.unravel_index(int(np.argmax(score)), score.shape)
    return float(score[p, q]), int(q * step), int(p * step)


def follow(video_frames: np.ndarray, first: int, box: dict, direction: int, stop: int) -> dict[int, tuple[dict, float]]:
    """A caixa de `first` seguida quadro a quadro até `stop` (sem incluir), para frente (1) ou para trás (-1).
    {quadro: (caixa, semelhança)}; para quando perde o alvo."""
    width, height = SIZE
    x, y, w, h = _pixels(box)
    template = video_frames[first, y:y + h, x:x + w].copy()
    if template.std() < 4:  # caixa lisa (escuro, céu): não dá para reconhecer
        return {}
    reach = max(10, int(0.6 * max(w, h)))
    step = 2 if w * h > 600 else 1
    found = {}
    for index in range(first + direction, stop, direction):
        left, top = max(0, x - reach), max(0, y - reach)
        area = video_frames[index, top:min(height, y + h + reach), left:min(width, x + w + reach)]
        score, dx, dy = _ncc(template, area, step)
        if score < LOST:
            break
        x, y = left + dx, top + dy
        found[index] = ({"x": x / width, "y": y / height, "w": w / width, "h": h / height}, score)
        if score >= LEARN:
            template = 0.9 * template + 0.1 * video_frames[index, y:y + h, x:x + w]
    return found


GAP = 1.5  # perdeu por até isso: a caixa vai em linha reta de onde estava até onde reaparece; mais que isso, incerto


def _bridge(best: dict[int, tuple[dict, float]]) -> dict[int, tuple[dict, float]]:
    """Liga os buracos curtos do rastreio (clarão, efeito na frente do personagem)."""
    frames = sorted(best)
    for a, b in zip(frames, frames[1:]):
        if 1 < b - a <= GAP * FPS + 1:
            box_a, box_b = best[a][0], best[b][0]
            for frame in range(a + 1, b):
                part = (frame - a) / (b - a)
                best[frame] = ({k: box_a[k] + (box_b[k] - box_a[k]) * part for k in "xywh"}, LOST)
    return best


def propagate(video_frames: np.ndarray, marks: list[dict]) -> list[dict]:
    """As marcas da IA ([{"t", "jogador", "alvo"}], t do início do trecho) viram uma por quadro, FPS por segundo.
    Quadro sem jogador que a IA viu por perto e o rastreio perdeu: {"incerto": True}."""
    count = len(video_frames)
    keys = sorted((min(count - 1, max(0, int(round(m["t"] * FPS)))), m) for m in marks)
    if not count or not keys:
        return []
    dense = []
    for role in ("jogador", "alvo"):
        best: dict[int, tuple[dict, float]] = {}
        for number, (index, mark) in enumerate(keys):
            if not mark.get(role):
                continue
            best[index] = (mark[role], 1.0)
            back = keys[number - 1][0] if number else -1
            ahead = keys[number + 1][0] if number + 1 < len(keys) else count
            for found in (follow(video_frames, index, mark[role], -1, back), follow(video_frames, index, mark[role], 1, ahead)):
                for frame, (box, score) in found.items():
                    if frame not in best or score > best[frame][1]:
                        best[frame] = (box, score)
        dense.append(_bridge(best))
    seen = {index for index, mark in keys if mark.get("jogador")}
    out = []
    for frame in range(count):
        player, target = dense[0].get(frame), dense[1].get(frame)
        mark = {"t": round(frame / FPS, 2), "jogador": player[0] if player else None, "alvo": target[0] if target else None}
        if min(keys, key=lambda k: abs(k[0] - frame))[1].get("pose"):  # vale a foto mais perto
            mark["pose"] = True
        # Perdeu entre fotos em que a IA viu o jogador: incerto. Longe delas (cutscene, menu), é só ausência.
        if not player and any(abs(frame - index) <= 3 * FPS for index in seen):
            mark["incerto"] = True
        out.append(mark)
    return out


def inside(marks: list[dict], keys: list[tuple[float, float, float, float]]) -> float:
    """Fração dos quadros com jogador e alvo inteiros (na largura) dentro do que a câmera mostra."""
    checked = ok = 0
    for mark in marks:
        boxes = [b for b in (mark.get("jogador"), mark.get("alvo")) if b]
        if mark.get("pose"):  # de perto, o boss enorme sai do quadro de propósito: vale o jogador
            boxes = boxes[:1]
        if not boxes:
            continue
        before = [k for k in keys if k[0] <= mark["t"]] or keys[:1]
        _, cx, _, shown = before[-1]
        left = min(max(0.0, cx - shown / 2), max(0.0, 1 - shown))
        checked += 1
        ok += all(b["x"] >= left - 0.01 and b["x"] + b["w"] <= left + shown + 0.01 for b in boxes)
    return ok / checked if checked else 1.0
