"""Acha a facecam na gravação, sem IA: o retângulo da câmera fica parado enquanto o jogo muda,
e dentro dele tem uma pessoa (tons de pele). Devolve a posição em frações da tela (0 a 1).

Live longa não é igual do começo ao fim: começa sem câmera, tem pausa, a câmera muda de canto. Por isso a procura é feita
por partes da gravação (`cameras_for`) e, em cada trecho, dá para saber quando cada câmera está na tela (`timeline`)."""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
from pathlib import Path

import numpy as np

W, H = 320, 180          # tamanho das fotos analisadas
EDGE = 22                # diferença de brilho que conta como borda
EDGE_OF_SCREEN = 0.85    # a beira da tela serve de moldura, mas perde para uma moldura de verdade
PERSISTENT = 0.6         # a borda tem que aparecer em 60% das fotos


def _frames(video: str | Path) -> tuple[np.ndarray, np.ndarray]:
    """Fotos espalhadas pela gravação inteira (uma a cada 5 s, no máximo 144) e o segundo de cada uma."""
    from ..download.youtube import probe_video
    duration = float(probe_video(video)["duration"])
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    frames, times = [], []
    for moment in np.linspace(duration * 0.01, duration * 0.985, int(np.clip(duration / 5, 48, 144))):
        raw = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{moment:.2f}", "-i", str(video), "-frames:v", "1",
                              "-vf", f"scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True).stdout
        if len(raw) == W * H * 3:
            frames.append(np.frombuffer(raw, dtype=np.uint8).reshape(H, W, 3))
            times.append(float(moment))
    return np.array(frames, dtype=np.float32), np.array(times)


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
            return EDGE_OF_SCREEN
        column = min(W - 2, max(0, x - 1))
        return float(down[y2, column] - down[y1, column]) / max(1, y2 - y1)

    def side_y(y: int, x1: int, x2: int) -> float:
        if y in (0, H):
            return EDGE_OF_SCREEN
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
    """Quais fotos não são repetidas. Em tela parada (pausa, imagem final) tudo parece fixo, não só a câmera."""
    if len(frames) < 2:
        return np.ones(len(frames), bool)
    return np.concatenate([[True], np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2, 3)) > 1.5])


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
        xs = np.array([x for x in range(0, W - width + 1, 2) if min(x, W - x - width) <= 16])
        for height in range(int(0.12 * H), int(0.6 * H) + 1, 2):
            if not 0.9 <= width / height <= 2.4:
                continue
            size = width * height
            if size * 1.0 <= best_score:  # nem todo calmo passaria do melhor
                continue
            x, y = np.meshgrid(xs, [y for y in range(0, H - height + 1, 2) if min(y, H - y - height) <= 16])
            inside = area(calm, x, y, x + width, y + height)
            x1, y1 = np.maximum(0, x - 6), np.maximum(0, y - 6)
            x2, y2 = np.minimum(W, x + width + 6), np.minimum(H, y + height + 6)
            around = (area(calm, x1, y1, x2, y2) - inside) / np.maximum(1, (x2 - x1) * (y2 - y1) - size)
            fits = (inside >= 0.8 * size) & (around <= 0.35) & (area(skin, x, y, x + width, y + height) >= 0.04 * size)
            score = np.where(fits, inside - 1.5 * (size - inside), 0.0)
            at = np.unravel_index(int(score.argmax()), score.shape)
            if score[at] > best_score:
                best, best_score = (int(x[at]), int(y[at]), width, height, inside[at] / size), float(score[at])
    if not best:
        return None
    x, y, width, height, sure = best
    return {"x": x / W, "y": y / H, "w": width / W, "h": height / H, "confianca": round(float(sure), 2)}


REGION = (64, 48)  # tamanho da câmera nas comparações
WINDOWS = (16, 8)  # fotos seguidas em que a câmera é procurada: ela só precisa estar em parte da gravação
ALIKE = 0.55       # correlação a partir da qual é "o mesmo quarto" (o jogo no lugar da câmera fica perto de 0)


def _alike(frames: np.ndarray, places: np.ndarray) -> np.ndarray:
    """Quanto cada foto da região se parece com o quarto (a melhor das referências), sem ligar para a claridade."""
    def normal(images):
        flat = images.reshape(len(images), -1).astype(np.float32)
        flat = flat - flat.mean(axis=1, keepdims=True)
        size = np.linalg.norm(flat, axis=1, keepdims=True)
        return np.where(size > 4.0 * flat.shape[1] ** 0.5, flat / np.maximum(size, 1e-6), 0.0)  # tela lisa não parece nada
    if not len(frames) or not len(places):
        return np.zeros(len(frames))
    return (normal(frames) @ normal(places).T).max(axis=1)


def _cut(frames: np.ndarray, box: dict) -> np.ndarray:
    """A região da câmera em cada foto, em cinza, no tamanho das comparações."""
    from PIL import Image
    x, y = int(round(box["x"] * W)), int(round(box["y"] * H))
    x2, y2 = min(W, max(x + 2, int(round((box["x"] + box["w"]) * W)))), min(H, max(y + 2, int(round((box["y"] + box["h"]) * H))))
    gray = frames[:, y:y2, x:x2].mean(axis=3).astype(np.uint8)
    return np.array([np.asarray(Image.fromarray(g).resize(REGION, Image.BILINEAR)) for g in gray], dtype=np.float32)


def _overlap(a: dict, b: dict) -> float:
    width = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    height = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
    shared = max(0.0, width) * max(0.0, height)
    return shared / (a["w"] * a["h"] + b["w"] * b["h"] - shared)


def _reference(regions: np.ndarray) -> np.ndarray | None:
    """O quarto, sem a pessoa se mexendo: a mediana das fotos que se parecem com o maior grupo."""
    likeness = np.array([_alike(regions, r[None]) for r in regions])
    leader = likeness[int((likeness >= ALIKE).sum(axis=1).argmax())] >= ALIKE
    return np.median(regions[leader], axis=0) if leader.sum() >= 6 else None


def _room_like(frames: np.ndarray, box: dict) -> bool:
    """O quarto quase não muda, bem menos que o jogo em volta. Texto do jogo no canto (missão, nome da área) também
    parece fixo, mas por trás das letras o jogo continua mexendo: quem marcou "câmera" sem ter webcam não ganha uma falsa."""
    gray = frames.mean(axis=3)
    change = np.median(np.abs(gray - np.median(gray, axis=0)), axis=0)
    inside = np.zeros((H, W), bool)
    x, y = int(round(box["x"] * W)), int(round(box["y"] * H))
    inside[y:y + max(1, int(round(box["h"] * H))), x:x + max(1, int(round(box["w"] * W)))] = True
    return float(np.median(change[inside])) <= max(1.5, 0.15 * float(np.median(change[~inside])))


def find_cameras(frames: np.ndarray, times: np.ndarray) -> list[dict]:
    """Todas as posições em que a câmera aparece, a mais comum primeiro. Cada uma com fotos de referência do quarto
    (a luz muda numa live longa) e os segundos em que foi vista."""
    keep = _moving(frames)
    frames, times = frames[keep], times[keep]
    spans = [(start, size) for size in WINDOWS for start in range(0, max(1, len(frames) - size + size // 2), size // 2)]
    cameras: list[dict] = []
    for start, size in spans:
        window = frames[start:start + size]
        if len(window) < 8:
            continue
        if any((_alike(_cut(window, c), np.array(c["lugar"])) >= ALIKE).mean() >= 0.7 for c in cameras):
            continue  # a câmera já conhecida está aqui
        box = find_camera(window) or find_still_camera(window)
        if not box or not _room_like(window, box):
            continue
        known = next((c for c in cameras if _overlap(c, box) > 0.5), None)
        place = _reference(_cut(window, known or box))
        if place is None:
            continue
        if known:
            known["lugar"].append(place)
        else:
            cameras.append({**box, "lugar": [place]})
    for camera in cameras:
        seen = _alike(_cut(frames, camera), np.array(camera["lugar"])) >= 0.7
        camera["vista"] = [round(float(t), 1) for t in times[seen]]
        camera["lugar"] = [place.round().astype(int).tolist() for place in camera["lugar"][:12]]
    cameras = [c for c in cameras if len(c["vista"]) >= 6]
    return sorted(cameras, key=lambda c: -len(c["vista"]))[:4]


_SEARCHING = threading.Lock()


def _cached(video: str | Path, name: str, make) -> list[dict]:
    import hashlib
    key = hashlib.sha1(str(Path(video).resolve()).encode()).hexdigest()[:12]
    cache = Path("cache") / "camera" / key / name
    with _SEARCHING:  # a busca automática e a prévia pedem a mesma coisa juntas: a segunda espera e lê do cache
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            found = make()
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(found), encoding="utf-8")
        return found


def cameras_for(video: str | Path) -> list[dict]:
    """As câmeras desta gravação, guardadas em cache/camera para não analisar de novo."""
    return _cached(video, "cameras-v4.json", lambda: find_cameras(*_frames(video)))


def camera_at(video: str | Path, box: dict) -> list[dict]:
    """A câmera num lugar escolhido à mão, com a aparência do quarto, para também saber quando ela some."""
    def make():
        frames, times = _frames(video)
        regions = _cut(frames, box)
        place = _reference(regions)
        if place is None:
            return [{**box, "lugar": [], "vista": []}]
        seen = _alike(regions, place[None]) >= ALIKE
        return [{**box, "lugar": [place.round().astype(int).tolist()], "vista": [round(float(t), 1) for t in times[seen]]}]
    return _cached(video, "canto-" + "-".join(f"{box[k]:.3f}" for k in "xywh") + ".json", make)


def detect_camera(video: str | Path) -> dict | None:
    """A câmera mais comum da gravação. None se não achar com segurança."""
    cameras = find_cameras(*_frames(video))
    return cameras[0] if cameras else None


def _steady(choice: list[int], shortest: int) -> list[int]:
    """Tira as trocas rápidas (mão na frente da câmera, clarão): cada estado dura pelo menos `shortest` fotos."""
    choice = list(choice)
    while True:
        runs, first = [], 0
        for i in range(1, len(choice) + 1):
            if i == len(choice) or choice[i] != choice[first]:
                runs.append((first, i))
                first = i
        short = min(runs, key=lambda r: r[1] - r[0], default=(0, len(choice)))
        if len(runs) < 2 or short[1] - short[0] >= shortest:
            return choice
        position = runs.index(short)
        near = [r for r in (runs[position - 1] if position else None,
                            runs[position + 1] if position + 1 < len(runs) else None) if r]
        longest = max(near, key=lambda r: r[1] - r[0])
        choice[short[0]:short[1]] = [choice[longest[0]]] * (short[1] - short[0])


def timeline(video: str | Path, cameras: list[dict], start: float, end: float) -> list[tuple[float, float, int | None]]:
    """Qual câmera está na tela em cada pedaço do trecho: (de, até, posição na lista ou None), contado do começo dele."""
    fps, length = 5, end - start
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    scores = []
    for camera in cameras:
        if not camera["lugar"]:  # escolhida à mão e sem quarto reconhecível: só resta confiar na pessoa
            return [(0.0, length, 0)]
        raw = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{max(0.0, start):.2f}", "-t", f"{length:.2f}", "-i", str(video),
                              "-an", "-vf", f"fps={fps}:round=up,crop=iw*{camera['w']:.4f}:ih*{camera['h']:.4f}:"
                                            f"iw*{camera['x']:.4f}:ih*{camera['y']:.4f},scale={REGION[0]}:{REGION[1]},format=gray",
                              "-f", "rawvideo", "-"], capture_output=True).stdout
        size = REGION[0] * REGION[1]
        frames = np.frombuffer(raw[: len(raw) // size * size], np.uint8).reshape(-1, REGION[1], REGION[0])
        scores.append(_alike(frames, np.array(camera["lugar"])))
    count = min((len(s) for s in scores), default=0)
    if not count:
        return [(0.0, length, None)]
    table = np.array([s[:count] for s in scores])
    choice = [int(table[:, i].argmax()) if table[:, i].max() >= ALIKE else -1 for i in range(count)]
    choice = _steady(choice, min(int(1.4 * fps), count))
    result, first = [], 0
    for i in range(1, count + 1):
        if i == count or choice[i] != choice[first]:
            result.append((first / fps, length if i == count else i / fps, None if choice[first] < 0 else choice[first]))
            first = i
    return result
