"""Música de fundo num vídeo já pronto: baixa, e ainda mais baixa quando o golpe soa. Sem IA e sem mexer na imagem.

A faixa é escolhida pela pessoa e precisa ser livre para usar (ex.: NCS, que só pede crédito). O vídeo sem música fica
guardado ao lado, e a ficha do corte anota a faixa, para o Aprendizado comparar Shorts com e sem música.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from .ffmpeg import _ffmpeg

UNDER = 10.0  # quanto a música fica abaixo do som do jogo (LU)
FADE = 0.8


def loudness(path: Path, start: float = 0.0, seconds: float | None = None) -> float:
    """Volume percebido (LUFS)."""
    cut = ["-ss", f"{start:.2f}", *(["-t", f"{seconds:.2f}"] if seconds else [])]
    done = subprocess.run([_ffmpeg(), "-hide_banner", "-nostats", *cut, "-i", str(path), "-vn", "-af", "ebur128", "-f", "null", "-"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    found = re.findall(r"^\s+I:\s+(-?[\d.]+) LUFS", done.stderr, re.M)
    if not found:
        raise RuntimeError(f"Não deu para medir o som de {Path(path).name}.")
    return float(found[-1])


def _seconds(video: Path) -> float:
    done = subprocess.run([shutil.which("ffprobe") or "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                           "format=duration", "-of", "csv=p=0", str(video)], capture_output=True, text=True, check=True)
    return float(done.stdout.strip())


def _samples(path: Path, rate: int = 8000):
    import numpy as np
    done = subprocess.run([_ffmpeg(), "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"],
                          capture_output=True)
    return np.frombuffer(done.stdout, np.int16).astype("float32")


def strongest_entry(track: Path, seconds: float) -> float:
    """Onde a música "entra": o maior salto de volume (4 s antes contra 8 s depois) que ainda cobre o vídeo todo.
    O Short abre no golpe mais forte, então a música também começa na parte forte."""
    import numpy as np
    data, step = _samples(track), 800  # passos de 0,1 s
    if len(data) < step * 200:
        return 0.0
    power = (data[:len(data) // step * step].reshape(-1, step) ** 2).mean(1)
    total = np.concatenate([[0.0], np.cumsum(power)])
    last = min(len(power) - 80, int(len(power) - seconds * 10))
    best, where = 0.0, 0
    for i in range(40, last + 1):
        jump = (total[i + 80] - total[i]) / 80 - (total[i] - total[i - 40]) / 40
        if jump > best:
            best, where = jump, i
    return where / 10


def mix(video: Path, track: Path, output: Path, seconds: float, start: float | None = None, under: float = UNDER) -> dict:
    """Escreve `output` com a imagem intacta e o som do jogo + música. Devolve o que valeu."""
    video, track, output = Path(video), Path(track), Path(output)
    if output.resolve() == video.resolve():
        raise ValueError("A saída não pode ser o próprio vídeo.")
    start = strongest_entry(track, seconds) if start is None else start
    game = loudness(video)
    gain = game - under - loudness(track, start, seconds)
    graph = (f"[1:a]aresample=48000,aformat=channel_layouts=stereo,volume={gain:.2f}dB,afade=t=in:d=0.05,"
             f"afade=t=out:st={max(0.0, seconds - FADE):.2f}:d={FADE}[m];"
             "[0:a]aresample=48000,aformat=channel_layouts=stereo,asplit[g][key];"
             "[m][key]sidechaincompress=threshold=0.16:ratio=3:attack=8:release=220[low];"
             "[g][low]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.84:level=false[a]")
    done = subprocess.run([_ffmpeg(), "-v", "error", "-y", "-i", str(video), "-stream_loop", "-1", "-ss", f"{start:.2f}", "-i", str(track),
                           "-filter_complex", graph, "-map", "0:v:0", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "320k",
                           "-t", f"{seconds:.3f}", "-movflags", "+faststart", str(output)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode:
        output.unlink(missing_ok=True)
        raise RuntimeError(f"A música não entrou: {done.stderr.strip()[-300:]}")
    return {"faixa": track.stem, "inicio": round(start, 1), "abaixo": under}


def add(folder: Path, track: Path, credit: str, name: str = "", start: float | None = None, under: float = UNDER) -> Path:
    """Põe música no vídeo pronto de um corte. Refazer parte sempre do vídeo sem música."""
    import json

    from .. import ficha, youtube
    if youtube.sent(folder):
        raise RuntimeError("Este corte já foi para o YouTube: a música não mudaria o que está lá.")
    if not credit.strip():
        raise ValueError("Falta o crédito da música.")
    result = youtube.read_result(folder)
    clean = Path((result.get("musica") or {}).get("sem_musica") or result["video"])
    if not clean.exists():
        raise RuntimeError(f"O vídeo sem música não está mais aqui: {clean.name}. Gere o corte de novo.")
    output = clean.with_name(f"{clean.stem}-musica.mp4")
    used = mix(clean, track, output, _seconds(clean), start, under)
    if name:
        used["faixa"] = name
    with youtube._LOCK:
        result = youtube.read_result(folder)
        result.update(video=str(output), musica={**used, "credito": credit.strip(), "sem_musica": str(clean)})
        (folder / "resultado.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    ficha.save(folder, {**ficha.load(folder), "musica": used})
    return output


def with_credit(description: str, result: dict) -> str:
    """A descrição com o crédito da música, uma vez só."""
    credit = (result.get("musica") or {}).get("credito", "")
    return description if not credit or credit in (description or "") else f"{(description or '').rstrip()}\n\n{credit}"
