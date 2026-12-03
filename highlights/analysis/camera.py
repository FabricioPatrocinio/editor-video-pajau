"""Acha a facecam na gravação, sem IA: o retângulo da câmera fica parado enquanto o jogo muda,
e dentro dele tem uma pessoa (tons de pele). Devolve a posição em frações da tela (0 a 1)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np

W, H = 320, 180          # tamanho das fotos analisadas
EDGE = 22                # diferença de brilho que conta como borda
PERSISTENT = 0.6         # a borda tem que aparecer em 60% das fotos


def _frames(video: str | Path, count: int = 48) -> np.ndarray:
    from ..download.youtube import probe_video
    duration = float(probe_video(video)["duration"])
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    frames = []
    for moment in np.linspace(duration * 0.05, duration * 0.95, count):
        raw = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{moment:.2f}", "-i", str(video), "-frames:v", "1",
                              "-vf", f"scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True).stdout
        if len(raw) == W * H * 3:
            frames.append(np.frombuffer(raw, dtype=np.uint8).reshape(H, W, 3))
    return np.array(frames, dtype=np.float32)


def _skin(frames: np.ndarray) -> np.ndarray:
    """Fração de fotos em que cada pixel tem tom de pele (faixa clássica no espaço YCrCb)."""
    r, g, b = frames[..., 0], frames[..., 1], frames[..., 2]
    cr = 128 + 0.5 * r - 0.4187 * g - 0.0813 * b
    cb = 128 - 0.1687 * r - 0.3313 * g + 0.5 * b
    return ((cr > 135) & (cr < 175) & (cb > 80) & (cb < 128)).mean(axis=0)


def _lines(persistent: np.ndarray, axis: int, keep: int = 14) -> list[int]:
    """As linhas (ou colunas) com mais borda fixa, sem repetir vizinhas."""
    strength = persistent.sum(axis=axis)
    chosen: list[int] = []
    for index in np.argsort(strength)[::-1]:
        if strength[index] < 6:
            break
        if all(abs(int(index) - c) > 3 for c in chosen):
            chosen.append(int(index))
        if len(chosen) == keep:
            break
    return chosen


def find_camera(frames: np.ndarray) -> dict | None:
    if len(frames) < 8:
        return None
    gray = frames.mean(axis=3)
    vertical = (np.abs(np.diff(gray, axis=2)) > EDGE).mean(axis=0) > PERSISTENT    # bordas entre colunas
    horizontal = (np.abs(np.diff(gray, axis=1)) > EDGE).mean(axis=0) > PERSISTENT  # bordas entre linhas
    down = np.vstack([np.zeros((1, W - 1)), np.cumsum(vertical, axis=0)])          # soma ao longo de cada coluna
    across = np.hstack([np.zeros((H - 1, 1)), np.cumsum(horizontal, axis=1)])      # soma ao longo de cada linha
    skin = _skin(frames)

    def side_x(x: int, y1: int, y2: int) -> float:  # cobertura de borda na lateral x (a borda da tela conta)
        if x in (0, W):
            return 1.0
        column = min(W - 2, max(0, x - 1))
        return float(down[y2, column] - down[y1, column]) / max(1, y2 - y1)

    def side_y(y: int, x1: int, x2: int) -> float:
        if y in (0, H):
            return 1.0
        row = min(H - 2, max(0, y - 1))
        return float(across[row, x2] - across[row, x1]) / max(1, x2 - x1)

    # A diferença na posição j é a fronteira entre os pixels j e j+1: o retângulo começa em j+1.
    xs = sorted(set([j + 1 for j in _lines(vertical, 0)] + [0, W]))
    ys = sorted(set([j + 1 for j in _lines(horizontal, 1)] + [0, H]))
    best, best_score = None, 0.0
    for i, x1 in enumerate(xs):
        for x2 in xs[i + 1:]:
            width = x2 - x1
            if not 0.12 * W <= width <= 0.5 * W:
                continue
            for j, y1 in enumerate(ys):
                for y2 in ys[j + 1:]:
                    height = y2 - y1
                    if not 0.12 * H <= height <= 0.6 * H or not 0.9 <= width / height <= 2.4:
                        continue
                    sides = [side_x(x1, y1, y2), side_x(x2, y1, y2), side_y(y1, x1, x2), side_y(y2, x1, x2)]
                    if min(sides) < 0.6:
                        continue
                    people = float(skin[y1:y2, x1:x2].mean())
                    if people < 0.04:
                        continue  # retângulo fixo sem gente: minimapa, painel do jogo...
                    # Quem decide é a borda fixa; a pele só confirma que tem gente (não premia recortar o rosto).
                    score = sum(sides) / 4 + 0.05 * min(people / 0.1, 1.0)
                    if score > best_score:
                        best, best_score = (x1, y1, width, height), score
    if not best:
        return None
    x, y, width, height = best
    return {"x": x / W, "y": y / H, "w": width / W, "h": height / H, "confianca": round(best_score, 2)}


def _moving(frames: np.ndarray) -> np.ndarray:
    """Tira as fotos repetidas (tela final parada, pausa): nelas tudo parece fixo, não só a câmera."""
    if len(frames) < 2:
        return frames
    return frames[np.concatenate([[True], np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2, 3)) > 1.5])]


def find_still_camera(frames: np.ndarray) -> dict | None:
    """Segunda tentativa, para câmera sem moldura nítida: o quarto fica parado enquanto o jogo muda o tempo todo.
    Procura, perto das bordas da tela, o maior retângulo calmo, cercado de movimento e com uma pessoa dentro."""
    if len(frames) < 8:
        return None
    gray = frames.mean(axis=3)
    change = np.median(np.abs(gray - np.median(gray, axis=0)), axis=0)  # quanto cada ponto da tela costuma mudar
    total = lambda mask: np.pad(mask.astype(float), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    calm, skin = total(change < 0.35 * np.median(change)), total(_skin(frames))
    area = lambda t, x1, y1, x2, y2: t[y2, x2] - t[y1, x2] - t[y2, x1] + t[y1, x1]
    best, best_score = None, 0.0
    for width in range(int(0.12 * W), W // 2 + 1, 2):
        xs = [x for x in range(0, W - width + 1, 2) if min(x, W - x - width) <= 16]
        for height in range(int(0.12 * H), int(0.6 * H) + 1, 2):
            if not 0.9 <= width / height <= 2.4:
                continue
            size = width * height
            for y in (y for y in range(0, H - height + 1, 2) if min(y, H - y - height) <= 16):
                for x in xs:
                    inside = area(calm, x, y, x + width, y + height)
                    score = inside - 1.5 * (size - inside)
                    if inside < 0.8 * size or score <= best_score or \
                            area(skin, x, y, x + width, y + height) < 0.04 * size:
                        continue
                    x1, y1, x2, y2 = max(0, x - 6), max(0, y - 6), min(W, x + width + 6), min(H, y + height + 6)
                    around = (area(calm, x1, y1, x2, y2) - inside) / max(1, (x2 - x1) * (y2 - y1) - size)
                    if around <= 0.35:
                        best, best_score = (x, y, width, height, inside / size), score
    if not best:
        return None
    x, y, width, height, sure = best
    return {"x": x / W, "y": y / H, "w": width / W, "h": height / H, "confianca": round(float(sure), 2)}


def camera_for(video: str | Path) -> dict | None:
    """Câmera desta gravação, guardada em cache/camera para não analisar de novo."""
    import hashlib
    key = hashlib.sha1(str(Path(video).resolve()).encode()).hexdigest()[:12]
    return detect_camera(video, Path("cache") / "camera" / key)


def detect_camera(video: str | Path, cache_dir: Path | None = None) -> dict | None:
    """Detecta (e guarda) onde está a facecam desta gravação. None se não achar com segurança."""
    cache = (cache_dir / "camera-v2.json") if cache_dir else None
    if cache and cache.exists():
        data = json.loads(cache.read_text(encoding="utf-8"))
        return data or None
    frames = _moving(_frames(video))
    found = find_camera(frames) or find_still_camera(frames)
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(found or {}), encoding="utf-8")
    return found
