"""Barra de vida do jogador: o PC mede, quadro a quadro, quanto dela está cheia.

Barra caindo = golpe sofrido. Barra zerada = morte. É isso que faz o "Ignorar golpes sofridos / mortes"
valer de verdade, sem depender da IA enxergar um golpe de meio segundo numa foto.
A IA só diz uma vez onde a barra fica na tela (locate_bar); a medição é toda local.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np

FPS = 8
SAMPLE_W, SAMPLE_H = 480, 8


def crop_filter(box: dict) -> str:
    """Recorta a barra com folga à direita: a caixa pode ter sido achada com a vida pela metade,
    e a barra cresce quando o personagem evolui."""
    width = min(box["w"] * 1.7, 1 - box["x"])
    return (f"crop=iw*{width:.4f}:ih*{box['h']:.4f}:iw*{box['x']:.4f}:ih*{box['y']:.4f},"
            f"scale={SAMPLE_W}:{SAMPLE_H},fps={FPS}:round=up")


def measure_fill(video: str | Path, start: float, end: float, box: dict) -> list[tuple[float, float]]:
    """(segundo na live, quanto da barra está cheia de 0 a 1). Barra fora da tela = 0."""
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    raw = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{max(0.0, start):.2f}", "-t", f"{end - start:.2f}",
                          "-i", str(video), "-an", "-vf", crop_filter(box), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True).stdout
    size = SAMPLE_W * SAMPLE_H * 3
    return fill_series(np.frombuffer(raw[: len(raw) // size * size], np.uint8).reshape(-1, SAMPLE_H, SAMPLE_W, 3), start)


def fill_series(frames: np.ndarray, start: float) -> list[tuple[float, float]]:
    """Quanto da barra está cheia em cada quadro recortado dela."""
    if not len(frames):
        return []
    line = np.median(frames[:, 2:-2].astype(np.float32), axis=1)        # (quadros, colunas, rgb)
    tone = line / np.maximum(line.sum(axis=2, keepdims=True), 1)        # a cor, sem o brilho
    left = np.median(line[:, 10:40], axis=1)                            # o começo da barra: a cor dela neste quadro
    left_tone = left / np.maximum(left.sum(axis=1, keepdims=True), 1)
    colorful = (left.max(axis=1) > 60) & (left.max(axis=1) - left.min(axis=1) > 30)
    if not colorful.any():
        return [(start + i / FPS, 0.0) for i in range(len(line))]
    usual = np.median(left_tone[colorful], axis=0)
    visible = colorful & (np.abs(left_tone - usual).sum(axis=1) < 0.2)  # senão é cenário ou clarão, não a barra
    same = (np.abs(tone - left_tone[:, None]).sum(axis=2) < 0.24) & (line.max(axis=2) > 0.5 * left.max(axis=1)[:, None])
    same[:, :10] = True
    runs = np.zeros(len(line))
    for i in np.where(visible)[0]:
        off = np.where(~same[i])[0]
        # O fim é a primeira falha de 3 colunas seguidas (a textura da barra tem falhinhas menores).
        ends = [c for c in off if c + 2 < SAMPLE_W and not same[i, c:c + 3].any()]
        runs[i] = ends[0] if ends else SAMPLE_W
    # Vida cheia = o maior comprimento que se repete (4% das leituras); clarões passam da ponta só por instantes.
    seen = runs[visible]
    repeated = [r for r in np.unique(seen) if (np.abs(seen - r) <= 3).mean() >= 0.04]
    full = max(1.0, float(max(repeated) if repeated else np.percentile(seen, 90)))
    return [(start + i / FPS, float(min(1.0, r / full))) for i, r in enumerate(runs)]


def events(series: list[tuple[float, float]], drop: float = 0.025) -> dict:
    """Golpes sofridos (a vida cai e fica mais baixa) e mortes (a vida, já baixa, some e volta cheia ou não volta).

    Compara a vida típica do segundo antes com a do segundo depois: tremida, clarão e barra sumindo
    (tela preta, golpe especial, menu) não contam. "perdas": quanto da barra cada golpe tirou."""
    visible = [(t, f) for t, f in series if f > 0.02]
    times, values = np.array([t for t, _ in visible]), np.array([f for _, f in visible])
    hits: list[tuple[float, float]] = []
    drops = []
    for i, t in enumerate(times):
        before, after = values[(times >= t - 1) & (times < t)], values[(times > t) & (times <= t + 1)]
        fell = len(before) >= 3 and len(after) >= 3
        # Queda de verdade separa os dois lados. Leitura que treme entre dois valores se mistura e não é golpe.
        apart = fell and np.percentile(before, 25) - np.percentile(after, 75) >= drop * 0.8
        if apart:
            later = values[(times > t + 0.5) & (times <= t + 3)]  # e continua baixa
            apart = len(later) < 3 or np.median(before) - np.percentile(later, 75) >= 0.6 * (np.median(before) - np.median(after))
        drops.append(float(np.median(before) - np.median(after)) if apart else 0.0)
    drops = np.array(drops)
    while len(drops) and drops.max() >= drop:
        center = int(np.argmax(drops))
        same_drop = np.where((np.abs(times - times[center]) <= 1) & (drops >= drops[center] - 1e-6))[0]
        hits.append((round(float(times[same_drop].mean()), 2), round(float(drops[center]), 3)))
        drops[np.abs(times - times[center]) <= 1.2] = 0
    deaths: list[float] = []
    gone_at, before = None, None
    for t, f in series + [(series[-1][0] + 99, -1.0)] if series else []:
        if 0 <= f <= 0.02:
            if gone_at is None:
                recent = values[(times >= t - 2) & (times < t - 0.4)]
                gone_at, before = t, (float(np.median(recent)) if len(recent) >= 3 else None)
            continue
        if gone_at is not None and before is not None and t - gone_at >= 1.5:
            # A barra volta aparecendo aos poucos (0,8 e logo 0,99): vale o primeiro segundo, não a primeira leitura.
            settled = [v for tt, v in series if t <= tt <= t + 1.0 and v > 0.02]
            back = float(np.median(settled)) if f >= 0 and settled else (f if f >= 0 else None)
            reborn = back is not None and back >= 0.95 and before <= 0.6
            if reborn or (before < 0.25 and (back is None or back > before + 0.2)):
                deaths.append(round(gone_at, 2))
        gone_at = None
    hits.sort()
    return {"golpes": [t for t, _ in hits], "perdas": [loss for _, loss in hits], "mortes": deaths}


def refills(series: list[tuple[float, float]], within: float = 8.0) -> tuple[int, float]:
    """(quantas quedas, fração delas que encheu sozinha em poucos segundos). Vida não faz isso; vigor e energia fazem."""
    found = events(series)
    back = 0
    for at, loss in zip(found["golpes"], found["perdas"]):
        before = np.median([f for t, f in series if at - 1.2 <= t < at and f > 0.02] or [0])
        back += any(f >= before - 0.3 * loss for t, f in series if at + 1 <= t <= at + within)
    return len(found["golpes"]), back / max(1, len(found["golpes"]))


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


def stripes(video: str | Path, times: list[float], box: dict) -> list[dict]:
    """As barras coloridas em volta da caixa que a IA apontou, da mais perto para a mais longe dela.
    Muitos jogos empilham vida e vigor a poucos pixels uma da outra, e a caixa da IA pode cair na errada."""
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    pad_x, pad_y = box["w"] * 0.25, max(box["h"] * 2.5, 0.022)
    area = {"x": max(0.0, box["x"] - pad_x), "y": max(0.0, box["y"] - pad_y)}
    area["w"], area["h"] = min(1 - area["x"], box["w"] + 2 * pad_x), min(1 - area["y"], box["h"] + 2 * pad_y)
    width, height = 480, 72
    frames = []
    for moment in times:
        raw = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{moment:.2f}", "-i", str(video), "-frames:v", "1",
                              "-vf", f"crop=iw*{area['w']:.4f}:ih*{area['h']:.4f}:iw*{area['x']:.4f}:ih*{area['y']:.4f},"
                                     f"scale={width}:{height}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True).stdout
        if len(raw) == width * height * 3:
            frames.append(np.frombuffer(raw, np.uint8).reshape(height, width, 3).astype(np.float32))
    if not frames:
        return []
    rgb = np.array(frames)
    lit = (rgb.max(axis=3) > 110) & (rgb.max(axis=3) - rgb.min(axis=3) > 45)  # (fotos, linhas, colunas)
    rows = lit.mean(axis=(0, 2))
    if rows.max() < 0.1:
        return []
    weight = np.maximum(lit.sum(axis=(0, 2)), 1)[:, None]
    color = (rgb * lit[..., None]).sum(axis=(0, 2)) / weight
    tone = color / np.maximum(color.sum(axis=1, keepdims=True), 1)
    # Uma barra é um bloco de linhas cheias da mesma cor: linha apagada ou cor nova começa outra.
    groups: list[list[int]] = []
    for row in range(height):
        if rows[row] < max(0.08, 0.3 * rows.max()):
            continue
        if groups and groups[-1][-1] == row - 1 and np.abs(tone[row] - tone[groups[-1]].mean(axis=0)).sum() < 0.16:
            groups[-1].append(row)
        else:
            groups.append([row])
    found = []
    for group in groups:
        if len(group) < 4:
            continue
        colored = lit[:, group].mean(axis=(0, 1)) > 0.3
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
        if width * 0.1 <= right - left < width * 0.95:  # de ponta a ponta do recorte é cenário, não barra
            found.append({"x": area["x"] + area["w"] * left / width, "y": area["y"] + area["h"] * group[0] / height,
                          "w": area["w"] * (right - left + 1) / width, "h": area["h"] * len(group) / height})
    for bar in found:  # barras alinhadas têm o mesmo tamanho: a que está quase vazia na foto ganha o da vizinha
        bar["w"] = max([o["w"] for o in found if abs(o["x"] - bar["x"]) < 0.004])
    middle = lambda b: b["y"] + b["h"] / 2
    return sorted(found, key=lambda b: abs(middle(b) - middle(box)))


def life_bar(video: str | Path, times: list[float], box: dict, spans: list[tuple[float, float]]) -> dict | None:
    """Das barras em volta da caixa da IA, a que se comporta como vida: cai e continua baixa.
    Só troca a mais perto da caixa se ela vive enchendo sozinha (vigor, energia, postura) e outra não."""
    bars = stripes(video, times, box)
    if len(bars) < 2:
        return bars[0] if bars else None
    habits = []
    for bar in bars[:3]:
        falls = back = seen = 0
        for start, end in spans:
            series = measure_fill(video, start, end, bar)
            count, ratio = refills(series)
            falls, back = falls + count, back + count * ratio
            seen += sum(f > 0.02 for _, f in series) / max(1, len(series)) / len(spans)
        habits.append((falls, back / max(1, falls), seen))
    first = habits[0]
    if first[0] >= 4 and first[1] >= 0.5:
        calm = [i for i, (falls, ratio, seen) in enumerate(habits) if i and seen >= 0.5 * first[2] and
                (ratio <= first[1] - 0.25 or falls <= 0.4 * first[0])]
        if calm:
            return bars[min(calm, key=lambda i: habits[i][0] * habits[i][1])]
    return bars[0]


# ---------------- A luta toda: quanto o jogador apanhou ----------------
LOOK_BACK = 360.0  # procura o começo da luta até 6 min antes do primeiro trecho
GONE = 4.0         # barra sumida por esse tempo e de volta cheia = morreu ou começou outra luta
ENTRY = 15.0       # o trecho pode abrir na entrada do chefe, com a barra ainda escondida


def life_total(frames: np.ndarray) -> np.ndarray:
    """Vida por quadro, em colunas da barra, somando as fileiras da mesma cor (o DMC5 guarda a vida em duas).
    `frames`: recorte de 6 alturas de barra, com a barra conhecida na 3ª (ver fight_life)."""
    rgb = frames.astype(np.float32)
    lit = (rgb.max(axis=3) > 90) & (rgb.max(axis=3) - rgb.min(axis=3) > 45)
    tone = rgb / np.maximum(rgb.sum(axis=3, keepdims=True), 1)
    unit = frames.shape[1] // 6
    own = slice(2 * unit, 3 * unit)
    start = lit[:, own, 5:30]
    if not start.any():
        return np.zeros(len(frames))
    usual = np.median(tone[:, own, 5:30][start], axis=0)
    same = lit & (np.abs(tone - usual).sum(axis=3) < 0.2)
    total = np.zeros(len(frames))
    for band in (slice(0, 2 * unit - 1), own, slice(3 * unit + 1, 6 * unit)):
        columns = same[:, band].sum(axis=1) >= 2
        for index, row in enumerate(columns):
            if row[5:30].mean() < 0.6:  # a fileira começa sempre na mesma ponta; solto no meio é cenário
                continue
            off = np.where(~row[5:])[0] + 5
            ends = [c for c in off if not row[c:c + 8].any()]  # as divisórias da barra têm poucas colunas
            total[index] += ends[0] if ends else len(row)
    return total


def fight_life(video: str | Path, start: float, end: float, box: dict) -> list[tuple[float, float]]:
    """(segundo, vida) só nos quadros-chave: dezenas de vezes mais rápido que decodificar tudo, e a perda de vida não
    precisa do instante exato."""
    ffmpeg, width, height = shutil.which("ffmpeg") or "ffmpeg", SAMPLE_W, 48
    start, top = max(0.0, start), max(0.0, box["y"] - 2 * box["h"])
    wide = min(box["w"] * 1.7, 1 - box["x"])
    run = subprocess.run([ffmpeg, "-v", "info", "-nostats", "-skip_frame", "nokey", "-ss", f"{start:.2f}", "-t",
                          f"{end - start:.2f}", "-i", str(video), "-an", "-fps_mode", "passthrough", "-vf",
                          f"crop=iw*{wide:.4f}:ih*{min(6 * box['h'], 1 - top):.4f}:iw*{box['x']:.4f}:ih*{top:.4f},"
                          f"showinfo,scale={width}:{height}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
    size = width * height * 3
    frames = np.frombuffer(run.stdout[: len(run.stdout) // size * size], np.uint8).reshape(-1, height, width, 3)
    times = [start + float(t) for t in re.findall(rb"pts_time:([\d.]+)", run.stderr)]
    if not len(frames):
        return []
    found: list[tuple[float, float]] = []
    for moment, life in zip(times, life_total(frames)):  # gravação com quadro-chave demais: 1 leitura por segundo basta
        if not found or moment - found[-1][0] >= 0.95:
            found.append((moment, float(life)))
    return found


def beaten(series: list[tuple[float, float]], first: float) -> dict | None:
    """Da luta que contém o segundo `first`: {"perdida": barras de vida perdidas, "fim": vida no fim, "segundos"}.
    None se a barra quase não aparece (não dá para afirmar nada)."""
    top = max((life for _, life in series), default=0.0)
    if top < 20:
        return None
    begin, gone = 0, None
    for index, (moment, life) in enumerate(series):
        if life <= 0.02 * top:
            gone = moment if gone is None else gone
            continue
        back = max(v for _, v in series[index:index + 4])  # a barra volta enchendo aos poucos
        if gone is not None and moment - gone >= GONE and back >= 0.9 * top and moment <= first + ENTRY:
            begin = index
        gone = None
    fight = series[begin:]
    seen = [(moment, life / top) for moment, life in fight if life > 0.02 * top]
    if len(seen) < 8 or len(seen) < 0.6 * len(fight):
        return None
    now, lost = seen[0][1], 0.0
    for (_, life), (_, after) in zip(seen[1:], seen[2:] + seen[-1:]):
        steady = max(life, after)  # um quadro só, coberto por um clarão, não é golpe
        if now - steady >= 0.025:
            lost, now = lost + now - steady, steady
        elif min(life, after) > now:
            now = min(life, after)
    return {"perdida": round(lost, 2), "fim": round(seen[-1][1], 2), "segundos": round(seen[-1][0] - seen[0][0])}
