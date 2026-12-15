"""Junta os clipes aplicando a transição escolhida (pela IA ou por você) antes de cada um."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from .quality import FINAL

# nome usado no plano -> (filtro xfade do FFmpeg, duração em segundos)
TRANSITIONS: dict[str, tuple[str, float] | None] = {
    "corte": None,
    "zoom": ("fade", 0.12),  # o mergulho é feito em _zoom_filter; o "zoomin" do FFmpeg vira um borrão quadriculado
    "flash": ("fadewhite", 0.25),
    "chicote": ("hblur", 0.3),
    "fade": ("fade", 0.5),
    "fade_preto": ("fadeblack", 0.8),
    "deslizar": ("slideleft", 0.4),
}


def _probe(clip: Path) -> tuple[float, bool]:
    ffprobe = shutil.which("ffprobe") or "ffprobe"
    data = json.loads(subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration:stream=codec_type,r_frame_rate", "-of", "json",
         str(clip)],
        check=True, capture_output=True, text=True,
    ).stdout)
    has_audio = any(stream.get("codec_type") == "audio" for stream in data.get("streams", []))
    return float(data["format"]["duration"]), has_audio


def _frame_rate(clip: Path) -> str:
    """fps do clipe como o FFmpeg escreve (ex.: "60/1", "60000/1001"), para não mudar o fps da gravação."""
    ffprobe = shutil.which("ffprobe") or "ffprobe"
    rate = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
                           "-of", "csv=p=0", str(clip)], capture_output=True, text=True).stdout.strip()
    return rate if rate and rate != "0/0" else "30"


def _size(clip: Path) -> tuple[int, int]:
    from .shorts import video_size
    return video_size(clip)


def _zoom_filter(size: tuple[int, int], length: float, enters: bool, leaves: bool) -> str:
    """Zoom de passagem: a cena que sai acelera para dentro (até 1,6x) e a que entra chega perto e assenta."""
    parts = []
    if enters:
        parts.append("0.35*pow(max(0,1-t/0.28),2)")
    if leaves:
        parts.append(f"0.6*pow(max(0,(t-{length - 0.25:.3f})/0.25),2)")
    if not parts:
        return ""
    zoom = f"(1+{'+'.join(parts)})"
    width, height = size
    return (f",scale=w='trunc({width}*{zoom}/2)*2':h='trunc({height}*{zoom}/2)*2':eval=frame:flags=bilinear,"
            f"crop={width}:{height},setsar=1")


def lively(items: list[dict]) -> list[dict]:
    """Salto para outro momento não fica em corte seco. Dentro da mesma luta, zoom e flash, que disfarçam o pulo; de uma
    cena para outra, chicote; entrando ou saindo de uma cena do jogo, dissolve."""
    used, result = 0, []
    for index, item in enumerate(items):
        last = items[index - 1] if index else None
        if last and last.get("kind") != "amostra" and item.get("transition", "corte") == "corte" and \
                not 0 <= item["start"] - last["end"] < 0.3:  # depois da prévia, corte seco
            if bool(item.get("cinematic")) != bool(last.get("cinematic")):
                style = "fade"
            elif item.get("id") != last.get("id"):
                style = "chicote"
            else:
                style = ("zoom", "flash")[used % 2]
                used += 1
            item = {**item, "transition": style}
        result.append(item)
    return result


def only_allowed(items: list[dict], allowed: list[str]) -> list[dict]:
    """As transições que o pedido citou, e nenhuma outra. Só "corte" = tudo seco."""
    used, result = 0, []
    for index, item in enumerate(items):
        if index and item.get("transition", "corte") not in allowed:
            item = {**item, "transition": allowed[used % len(allowed)]}
            used += 1
        result.append(item)
    return result


def recompresses(transitions: list[str]) -> bool:
    """Alguma transição obriga a comprimir de novo ao juntar? Só com cortes secos, os trechos são colados como estão."""
    return any(TRANSITIONS.get(name) for name in transitions[1:])


def join_with_transitions(clips: list[Path], transitions: list[str], output: Path) -> Path:
    """transitions[i] é a entrada do clipe i (a do primeiro é ignorada)."""
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    output.parent.mkdir(parents=True, exist_ok=True)
    probes = [_probe(clip) for clip in clips]
    wanted = [TRANSITIONS.get(name) for name in transitions[1:]]

    if len(clips) == 1 or not all(has_audio for _, has_audio in probes) or not any(wanted):
        concat = output.parent / "concat.txt"
        concat.write_text("".join(f"file '{clip.resolve().as_posix()}'\n" for clip in clips), encoding="utf-8")
        subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat),
                        "-c", "copy", str(output)], check=True)
        return output

    command = [ffmpeg, "-y", "-v", "error"]
    rate = _frame_rate(clips[0])
    size = _size(clips[0]) if "zoom" in transitions[1:] else (0, 0)
    filters = []
    for index, clip in enumerate(clips):
        command += ["-i", str(clip)]
        # O xfade exige o mesmo fps em todos os clipes: usa o da gravação (já limitado a 60 no corte).
        zoom = _zoom_filter(size, probes[index][0], index > 0 and transitions[index] == "zoom",
                            index + 1 < len(clips) and transitions[index + 1] == "zoom")
        filters.append(f"[{index}:v]fps={rate},setpts=PTS-STARTPTS{zoom},format=yuv420p,settb=AVTB[v{index}]")
        filters.append(f"[{index}:a]aformat=sample_rates=48000:channel_layouts=stereo,asetpts=PTS-STARTPTS[a{index}]")

    video, audio, length = "[v0]", "[a0]", probes[0][0]
    for index in range(1, len(clips)):
        clip_length = probes[index][0]
        choice = wanted[index - 1]
        out_v, out_a = f"[vx{index}]", f"[ax{index}]"
        if choice is None:
            filters.append(f"{video}{audio}[v{index}][a{index}]concat=n=2:v=1:a=1{out_v}{out_a}")
            length += clip_length
        else:
            name, duration = choice
            duration = min(duration, length / 3, clip_length / 3)
            filters.append(f"{video}[v{index}]xfade=transition={name}:duration={duration:.3f}:offset={length - duration:.3f}{out_v}")
            filters.append(f"{audio}[a{index}]acrossfade=d={duration:.3f}{out_a}")
            length += clip_length - duration
        video, audio = out_v, out_a

    command += ["-filter_complex", ";".join(filters), "-map", video, "-map", audio,
                *FINAL,
                "-movflags", "+faststart", str(output)]
    subprocess.run(command, check=True)
    return output


def preview_graph(video: str | Path, graph: str, look: dict, size: tuple[int, int], focus: float = 0.5) -> list[str]:
    """Filtros e saídas de uma prévia, já com o efeito no golpe."""
    from . import effects
    zoom, slow = effects.zoom_filter(look, *size, focus=focus), effects.sections(look)
    if zoom:
        graph = graph[:-3] + f"[near];[near]{zoom}[v]"
    rate, has_audio = effects.source_info(video) if slow else ("", False)
    if slow:
        graph = graph[:-3] + f"[real];[real]{effects.slow_video(slow, rate)}[v]"
    if slow and has_audio:
        return ["-filter_complex", f"{graph};{effects.slow_audio(slow, look['end'] - look['start'])}", "-map", "[v]",
                "-map", "[slow]"]
    return ["-filter_complex", graph, "-map", "[v]", "-map", "0:a?"]


def make_preview(video: str | Path, start: float, end: float, output: Path, look: dict | None = None) -> Path:
    """Prévia leve (360p) de um trecho, só para revisão na interface. `look`: o efeito no golpe (effects.py)."""
    if output.exists():
        return output
    output.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    width, height = _size(Path(video))
    wide = round(width * 360 / height / 2) * 2
    subprocess.run([
        ffmpeg, "-y", "-v", "error", "-ss", f"{start:.2f}", "-t", f"{max(1.0, end - start):.2f}", "-i", str(video),
        *preview_graph(video, f"[0:v]scale={wide}:360,setsar=1[v]", {**(look or {}), "start": start, "end": end}, (wide, 360),
                       float((look or {}).get("focus", 0.5))),
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30",
        "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(output),
    ], check=True)
    return output
