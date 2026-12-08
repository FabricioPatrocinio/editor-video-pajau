"""Efeito no golpe: zoom rápido no impacto e, nos mais fortes, câmera lenta.

Cada trecho tem no máximo um: "impact" (segundo da gravação) e "effect" ("", "zoom" ou "lenta"). Se o trecho foi
encurtado e o golpe ficou de fora, sai sem efeito."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np

EFFECTS = {"": "Nenhum", "zoom": "Zoom no golpe", "lenta": "Câmera lenta com zoom"}
# (de, até, velocidade), em segundos a partir do impacto: entra suave, segura o golpe e volta.
SLOW = [(-0.3, -0.1, 0.6), (-0.1, 0.7, 0.35), (0.7, 1.0, 0.6)]


def moment(item: dict) -> float | None:
    """O impacto, em segundos a partir do começo do trecho. None = sem efeito."""
    at = float(item.get("impact") or 0) - float(item["start"])
    return at if item.get("effect") in ("zoom", "lenta") and 0.3 <= at <= item["end"] - item["start"] - 0.2 else None


def sections(item: dict) -> list[tuple[float, float, float]]:
    """Os pedaços em câmera lenta, em segundos do trecho."""
    at, length = moment(item), item["end"] - item["start"]
    if at is None or item["effect"] != "lenta":
        return []
    return [(at + a, min(length, at + b), speed) for a, b, speed in SLOW if at + a < length - 0.05]


def extra(item: dict) -> float:
    """Quanto a câmera lenta (e a imagem congelada do tutorial) deixam o trecho mais longo."""
    from .tutorial import extra as frozen
    return sum((b - a) * (1 / speed - 1) for a, b, speed in sections(item)) + frozen(item)


def moved(t: float, slow: list[tuple[float, float, float]]) -> float:
    """Onde o segundo t do trecho vai parar depois da câmera lenta (para a legenda acompanhar)."""
    return t + sum(max(0.0, min(t, b) - a) * (1 / speed - 1) for a, b, speed in slow)


def zoom_filter(item: dict, width: int, height: int, focus: float = 0.5, strength: float = 0.2) -> str:
    """Entra seco no impacto e solta devagar, na direção de onde está a ação."""
    at = moment(item)
    if at is None:
        return ""
    bump = f"if(lt(t,{at:.2f}),exp(-pow((t-{at:.2f})/0.09,2)),exp(-pow((t-{at:.2f})/0.6,2)))"
    zoom = f"(1+{strength}*{bump})"
    return (f"scale=w='trunc({width}*{zoom}/2)*2':h='trunc({height}*{zoom}/2)*2':eval=frame:flags=bicubic,"
            f"crop={width}:{height}:(iw-ow)*{max(0.0, min(1.0, focus)):.3f}:(ih-oh)/2,setsar=1")


def slow_video(slow: list[tuple[float, float, float]], rate: str) -> str:
    late = "".join(f"+{1 / speed - 1:.4f}*clip(T-{a:.3f},0,{b - a:.3f})" for a, b, speed in slow)
    top, _, bottom = rate.partition("/")
    fps = float(top) / float(bottom or 1)
    # Gravação de 30 fps fica com poucos quadros na câmera lenta: mistura os vizinhos para não andar aos trancos.
    fill = f"framerate=fps={rate}:scene=100" if fps < 50 else f"fps={rate}"
    return f"setpts='(T{late})/TB',{fill}"


def slow_audio(slow: list[tuple[float, float, float]], length: float) -> str:
    """De [0:a] a [slow]: o som do golpe estica junto e fica grave, como em câmera lenta de verdade."""
    cuts, position = [], 0.0
    for a, b, speed in slow:
        cuts += [(position, a, 1.0)] * (a - position > 0.01) + [(a, b, speed)]
        position = b
    cuts += [(position, length, 1.0)] * (length - position > 0.05)
    names = "".join(f"[s{i}]" for i in range(len(cuts)))
    parts = [f"[0:a]aresample=48000,aformat=channel_layouts=stereo,asplit={len(cuts)}{names}"]
    for i, (a, b, speed) in enumerate(cuts):
        pitch = "" if speed == 1 else f",asetrate={round(48000 * speed)},aresample=48000"
        parts.append(f"[s{i}]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS{pitch}[p{i}]")
    return ";".join(parts) + ";" + "".join(f"[p{i}]" for i in range(len(cuts))) + f"concat=n={len(cuts)}:v=0:a=1[slow]"


def source_info(video: str | Path) -> tuple[str, bool]:
    """(fps até 60, tem áudio?)"""
    data = json.loads(subprocess.run([shutil.which("ffprobe") or "ffprobe", "-v", "error", "-show_entries",
                                      "stream=codec_type,avg_frame_rate", "-of", "json", str(video)],
                                     capture_output=True, text=True, check=True).stdout)["streams"]
    rate = next((s.get("avg_frame_rate", "") for s in data if s["codec_type"] == "video"), "")
    top, _, bottom = rate.partition("/")
    good = top.isdigit() and int(top) and (not bottom or (bottom.isdigit() and int(bottom)))
    if not good:
        rate = "30"
    elif int(top) / int(bottom or 1) > 60:
        rate = "60"
    return rate, any(s["codec_type"] == "audio" for s in data)


def snap(video: str | Path, at: float, radius: float = 0.6) -> float:
    """O segundo exato do impacto: em volta do palpite da IA, onde o som sobe de repente. Sem isso, fica o palpite."""
    start = max(0.0, at - radius - 0.2)
    raw = subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t",
                          f"{2 * radius + 0.4:.3f}", "-i", str(video), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                         capture_output=True).stdout
    sound = np.frombuffer(raw[: len(raw) // 2 * 2], np.int16).astype(np.float32) / 32768
    window = 200  # 25 ms
    if len(sound) < window * 12:
        return at
    loud = 10 * np.log10(np.maximum((sound[: len(sound) // window * window].reshape(-1, window) ** 2).mean(axis=1), 1e-8))
    rise = np.array([loud[i:i + 3].mean() - loud[max(0, i - 5):i].mean() if i >= 3 else 0.0 for i in range(len(loud) - 2)])
    best = int(np.argmax(rise))
    found = start + best * window / 8000
    return round(found, 2) if rise[best] >= 5 and abs(found - at) <= radius else at
