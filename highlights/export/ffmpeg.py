from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from ..models import Cut


def _ffmpeg() -> str:
    binary = shutil.which("ffmpeg")
    if not binary:
        raise RuntimeError("ffmpeg não encontrado. Instale com: sudo apt install ffmpeg")
    return binary


def export_cuts(video: str | Path, cuts: list[Cut], output_dir: str | Path, aspect: str = "16:9", mode: str = "precise",
                focuses: list[float] | None = None, shorts: dict | None = None, notes: list[str] | None = None,
                progress=None, hook: str = "", fade_out: float = 0.0, looks: list[dict] | None = None) -> list[Path]:
    """Corta cada trecho, com o efeito no golpe que estiver em `looks` ("impact" e "effect", effects.py). No 9:16 aplica o layout do Short e, se ligada, a legenda. Áudio sempre normalizado."""
    from .shorts import (_clean, camera_timeline, caption_top, copy_fonts, punch_filter, reaction_peaks, subtitles_ass, track_action,
                         vertical_graph, video_size)

    from . import effects

    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    video = Path(video).resolve()
    ffmpeg = _ffmpeg()
    vertical = aspect == "9:16"
    shorts = _clean({"subtitles": False, **(shorts or {})})
    if vertical and mode != "fast":
        from .shorts import with_camera
        shorts = with_camera(video, shorts, notes)
    width, height = video_size(video) if mode != "fast" else (0, 0)
    rate, has_audio = effects.source_info(video) if mode != "fast" else ("30", True)
    want_subtitles = vertical and mode != "fast" and bool(shorts.get("subtitles"))
    paths: list[Path] = []

    for index, cut in enumerate(cuts, 1):
        h = int(cut.start // 3600)
        m = int((cut.start % 3600) // 60)
        s = int(cut.start % 60)
        path = output_dir / f"clip_{index:02d}_{h:02d}h{m:02d}m{s:02d}s.mp4"
        command = [ffmpeg, "-y", "-v", "error", "-ss", str(cut.start), "-t", str(cut.duration), "-i", str(video)]
        if mode == "fast":
            command += ["-map", "0:v:0", "-map", "0:a?", "-c", "copy", str(path)]
            subprocess.run(command, check=True)
            paths.append(path)
            continue

        focus = focuses[index - 1] if focuses and index - 1 < len(focuses) else 0.5
        look = {**(looks[index - 1] if looks else {}), "start": cut.start, "end": cut.end}
        impact, slow = effects.moment(look), effects.sections(look)
        if vertical:
            track = None
            if shorts["follow"]:
                if progress:
                    progress(index - 1, len(cuts), "Seguindo a ação")
                track = track_action(video, cut.start, cut.end, focus)
            graph = vertical_graph(width, height, shorts, focus, track, camera_timeline(video, cut.start, cut.end, shorts))
            if shorts.get("punch"):
                punch = punch_filter([p for p in reaction_peaks(video, cut.start, cut.end)
                                      if impact is None or abs(p - impact) > 2])  # o golpe já tem o zoom dele
                if punch:
                    graph = graph[:-3] + f"[pre];[pre]{punch}[v]"
        else:
            # Mantém a resolução da live (até 1080p): nunca piora um vídeo que já é bom.
            size = (width // 2 * 2, height // 2 * 2) if height <= 1080 else (round(width * 1080 / height / 2) * 2, 1080)
            graph = f"[0:v]scale={size[0]}:{size[1]},setsar=1[v]"
        if impact is not None:
            zoom = effects.zoom_filter(look, *((1080, 1920) if vertical else size), focus=0.5 if vertical else focus)
            graph = graph[:-3] + f"[near];[near]{zoom}[v]"
        if slow:
            graph = graph[:-3] + f"[real];[real]{effects.slow_video(slow, rate)}[v]"

        words = []
        if want_subtitles:
            if progress:
                progress(index, len(cuts), "Escrevendo a legenda")
            words = [(effects.moved(a, slow), effects.moved(b, slow), text) for a, b, text in _words(video, cut, notes)]
        elif progress:
            progress(index, len(cuts), "Cortando")
        # O gancho vai no topo dos 3 primeiros segundos do Short (só no primeiro trecho).
        clip_hook = hook if vertical and index == 1 and (hook or "").strip() else None
        if words or clip_hook:
            name = f"clip_{index:02d}.ass"
            subtitles_ass(words, output_dir / name, caption_top(width, height, shorts), clip_hook)
            copy_fonts(output_dir)
            graph = graph[:-3] + f"[raw];[raw]ass={name}:fontsdir=.[v]"

        sound = "loudnorm=I=-14:TP=-1.5:LRA=11"
        if fade_out and index == len(cuts):  # música cortada seco no fim fica estranha: some devagar
            sound += f",afade=t=out:st={max(0.0, cut.duration + effects.extra(look) - fade_out):.2f}:d={fade_out:.2f}"
        if slow and has_audio:
            graph += f";{effects.slow_audio(slow, cut.duration)};[slow]{sound}[a]"
            command += ["-filter_complex", graph, "-map", "[v]", "-map", "[a]"]
        else:
            command += ["-filter_complex", graph, "-map", "[v]", "-map", "0:a?", "-af", sound]
        command += ["-ar", "48000",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-c:a", "aac", "-b:a", "160k",
                    # Mantém o fps da gravação (60 do OBS continua 60); acima de 60, limita em 60.
                    "-fpsmax", "60", "-movflags", "+faststart", str(path)]
        # Roda dentro da pasta dos cortes: o filtro da legenda recebe só o nome do arquivo, sem caminho.
        subprocess.run(command, check=True, cwd=output_dir)
        paths.append(path)
    return paths


def _words(video: Path, cut: Cut, notes: list[str] | None) -> list:
    try:
        from ..analysis.transcribe import transcribe_words
        return transcribe_words(video, cut.start, cut.end)
    except Exception as error:
        message = f"Legenda desligada: {error}"
        if notes is not None and message not in notes:
            notes.append(message)
        return []


def export_compilation(clips: list[Path], output: str | Path, crossfade: float = 0.0) -> Path:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = _ffmpeg()
    concat = output.parent / "concat.txt"
    concat.write_text("".join(f"file '{path.resolve().as_posix()}'\n" for path in clips), encoding="utf-8")

    if crossfade > 0:
        command = [ffmpeg, "-y", "-v", "error"]
        for clip in clips:
            command += ["-i", str(clip)]
        filters = []
        if len(clips) == 1:
            command += ["-c", "copy", str(output)]
        else:
            current = "[0:v]"
            for index in range(1, len(clips)):
                next_label = f"[v{index}]"
                if index == 1:
                    filters.append(f"[0:v][1:v]xfade=transition=fade:duration={crossfade}:offset=0[v1]")
                else:
                    filters.append(f"[v{index-1}][{index}:v]xfade=transition=fade:duration={crossfade}:offset=0[{next_label[1:-1]}]")
            command += ["-filter_complex", ";".join(filters), "-map", "[" + next_label[1:-1] + "]", "-c:v", "libx264", str(output)]
    else:
        command = [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat), "-c", "copy", str(output)]

    subprocess.run(command, check=True)
    return output
