"""Fotos pequenas em intervalos regulares, para a IA "olhar" a live sem assistir ao vídeo."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path


def _ffmpeg() -> str:
    binary = shutil.which("ffmpeg")
    if not binary:
        raise RuntimeError("ffmpeg não encontrado. Instale com: sudo apt install ffmpeg")
    return binary


def sample_frames(
    video: str | Path,
    out_dir: Path,
    interval: float,
    start: float = 0.0,
    duration: float | None = None,
    width: int = 256,
    fast: bool = False,
) -> list[tuple[float, Path]]:
    """Uma foto a cada `interval` segundos. Retorna [(segundo na live, caminho)].

    fast=True decodifica só quadros-chave: muito mais rápido para a live inteira,
    com precisão de ~1–2 s, suficiente para o mapa.
    """
    index_file = out_dir / "fotos-v2.json"  # v2: antes a foto "t" mostrava t + metade do intervalo
    if index_file.exists():
        return [(t, Path(p)) for t, p in json.loads(index_file.read_text(encoding="utf-8"))]

    out_dir.mkdir(parents=True, exist_ok=True)
    command = [_ffmpeg(), "-y", "-v", "error"]
    if fast:
        command += ["-skip_frame", "nokey"]
    if start > 0:
        command += ["-ss", f"{start:.2f}"]
    command += ["-i", str(video)]
    if duration is not None:
        command += ["-t", f"{duration:.2f}"]
    command += [
        # round=up: a foto i é exatamente a do segundo i * interval (o padrão pega metade do intervalo adiante).
        "-vf", f"fps=1/{interval}:round=up,scale={width}:-2", "-fps_mode", "vfr", "-q:v", "5",
        str(out_dir / "f_%05d.jpg"),
    ]
    subprocess.run(command, check=True)

    files = sorted(out_dir.glob("f_*.jpg"))
    frames = [(round(start + i * interval, 1), path) for i, path in enumerate(files)]
    index_file.write_text(json.dumps([(t, str(p)) for t, p in frames]), encoding="utf-8")
    return frames


def grab_frame(video: str | Path, second: float, path: Path, width: int = 256) -> Path:
    """Uma foto só, no segundo pedido."""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([_ffmpeg(), "-y", "-v", "error", "-ss", f"{second:.2f}", "-i", str(video), "-frames:v", "1",
                    "-vf", f"scale={width}:-2", "-q:v", "5", str(path)], check=True)
    return path


def keyframe_gap(video: str | Path) -> float:
    """De quantos em quantos segundos a gravação tem quadro-chave (o OBS costuma usar 2 s; vídeo baixado do YouTube, 5 s).
    As fotos rápidas do mapa só saem nos quadros-chave: mais perto que isso, a foto se repete."""
    try:
        run = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-skip_frame", "nokey", "-show_entries",
                              "frame=pts_time", "-read_intervals", "60%+60", "-of", "csv=p=0", str(video)],
                             capture_output=True, text=True, timeout=60)
        times = [float(x) for x in run.stdout.split() if x.strip()]
    except (OSError, subprocess.SubprocessError, ValueError):
        return 2.0
    gaps = sorted(b - a for a, b in zip(times, times[1:]) if b > a)
    return round(gaps[len(gaps) // 2], 1) if gaps else 2.0
