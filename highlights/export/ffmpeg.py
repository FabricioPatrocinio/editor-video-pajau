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


def _smart_marks(video: Path, cuts: list[Cut], folder: Path, shorts: dict, notes: list[str] | None) -> dict:
    """Câmera inteligente (ai/framing.py): a IA marca jogador e alvo. Desligada, ou se falhar, fica o enquadramento de sempre."""
    from ..ai.config import env_flag
    # Desligada por padrão: liga na tela ("Câmera inteligente") ou com PAJAU_ENQUADRAR=1.
    if not (shorts["follow"] and shorts["layout"] == "jogo" and (shorts.get("smart") or env_flag("PAJAU_ENQUADRAR", False))):
        return {}
    try:
        from ..ai.framing import mark
        marks, used = mark(video, [(c.start, c.end) for c in cuts], folder)
        if used and notes is not None:
            notes.append(f"Câmera inteligente: {used}")
        return marks
    except Exception as error:
        from ..log import problem
        problem("shorts.enquadrar", error, pasta=str(folder))
        if notes is not None:
            notes.append("⚠️ A câmera inteligente falhou: o Short usou o enquadramento de sempre.")
        return {}


def _smart_path(smart: dict, cut: Cut, width: int, height: int, shorts: dict, video: Path | None = None,
                notes: list[str] | None = None):
    """O caminho da câmera para este trecho, ou None (aí segue o movimento, como antes). Com o vídeo, o PC segue
    jogador e alvo entre as fotos da IA (export/track.py); se isso falhar, vale só o que a IA marcou."""
    from ..ai.framing import key
    from .framing import path
    from .shorts import _even, game_box
    marks = smart.get(key(cut.start, cut.end))
    if not marks:
        return None
    aspect, _ = game_box(width, height, float(shorts["zoom"]))
    shown = min(width, _even(height * aspect)) / width
    if video is not None:
        from . import track
        try:
            dense = track.propagate(track.frames(video, cut.start, cut.end), marks)
            keys = path(dense, shown) if dense else None
            if keys:
                share = track.inside(dense, keys)
                if notes is not None and share < 0.9:  # a meta da #46: os dois no quadro em 90% do tempo
                    notes.append(f"⚠️ Câmera inteligente: jogador e alvo ficaram no quadro em {round(share * 100)}% do "
                                 f"trecho de {cut.start:.0f} s. Confira esse pedaço.")
                return keys
        except Exception as error:
            from ..log import problem
            problem("shorts.rastreio", error)
    return path(marks, shown)


def _opened(keys, moment: float, width: int, height: int, shorts: dict) -> bool:
    """A câmera inteligente abriu neste segundo? Aí o zoom de reação ficaria por cima do golpe largo."""
    from .framing import opened
    from .shorts import _even, game_box
    aspect, _ = game_box(width, height, float(shorts["zoom"]))
    return opened(keys, min(width, _even(height * aspect)) / width, moment)


def export_cuts(video: str | Path, cuts: list[Cut], output_dir: str | Path, aspect: str = "16:9", mode: str = "precise",
                focuses: list[float] | None = None, shorts: dict | None = None, notes: list[str] | None = None,
                progress=None, hook: str = "", fade_out: float = 0.0, looks: list[dict] | None = None, draft: bool = False,
                fps: str = "") -> list[Path]:
    """Corta cada trecho, com o efeito no golpe que estiver em `looks` ("impact" e "effect", effects.py). draft: os trechos ainda vão ser juntados
    com transições. No 9:16 aplica o layout do Short e, se ligada, a legenda. Áudio sempre normalizado."""
    from .shorts import (_clean, camera_timeline, caption_top, copy_fonts, punch_filter, reaction_peaks, subtitles_ass, track_action,
                         vertical_graph, video_size)

    from . import effects, quality, tutorial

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
    if vertical and mode != "fast" and progress:
        progress(0, len(cuts), "Câmera inteligente")
    smart = _smart_marks(video, cuts, output_dir.parent, shorts, notes) if vertical and mode != "fast" else {}
    paths: list[Path] = []
    # O gancho vai no primeiro trecho de verdade: depois da prévia, quando a luta começa.
    hook_at = next((n for n, row in enumerate(looks or [], 1) if row.get("kind") != "amostra"), 1)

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
                track = _smart_path(smart, cut, width, height, shorts, video, notes) or track_action(video, cut.start, cut.end, focus)
            graph = vertical_graph(width, height, shorts, focus, track, camera_timeline(video, cut.start, cut.end, shorts))
            if shorts.get("punch"):
                wide = track if track and len(track[0]) == 4 else None
                punch = punch_filter([p for p in reaction_peaks(video, cut.start, cut.end)
                                      if (impact is None or abs(p - impact) > 2)  # o golpe já tem o zoom dele
                                      and not (wide and _opened(wide, p, width, height, shorts))])  # câmera aberta: golpe largo
                if punch:
                    graph = graph[:-3] + f"[pre];[pre]{punch}[v]"
        else:
            size = quality.wide_size(width, height)
            graph = f"[0:v]scale={size[0]}:{size[1]}:flags=lanczos,setsar=1[v]"
        # Tutorial: círculo ou seta desenhados na gravação, antes do recorte (andam junto com a câmera do Short).
        drawn = tutorial.marks(look)
        if drawn:
            chain, names = tutorial.mark_graph(drawn, width, height, 1)
            for name, mark in zip(names, drawn):
                tutorial.mark_image(mark["forma"], int(height * 0.22), output_dir / name)
            command += [arg for name in names for arg in ("-i", name)]
            graph = f"{chain};{graph.replace('[0:v]', '[marked]')}"
        if impact is not None:
            zoom = effects.zoom_filter(look, *(quality.SHORT_SIZE if vertical else size), focus=0.5 if vertical else focus)
            graph = graph[:-3] + f"[near];[near]{zoom}[v]"
        if slow:
            graph = graph[:-3] + f"[real];[real]{effects.slow_video(slow, rate)}[v]"
        # Tutorial: imagem congelada nos passos que pedem, e o texto de cada passo (export/tutorial.py).
        frozen = [effects.moved(t, slow) for t in tutorial.freezes(look)]
        if frozen:
            graph = graph[:-3] + f"[moving];[moving]{tutorial.freeze_video(frozen, rate)}[v]"
        tips = tutorial.timed(look, slow)
        if vertical and index == hook_at and (hook or "").strip():  # o gancho ocupa o topo no começo: o passo espera ele sair
            from .shorts import HOOK_SECONDS
            moved_tips = []
            for number, (a, b, text, still) in enumerate(tips):
                if a < HOOK_SECONDS:
                    nxt = tips[number + 1][0] - 0.05 if number + 1 < len(tips) else b + tutorial.SHOW
                    a, b = HOOK_SECONDS, min(nxt, max(b, HOOK_SECONDS + tutorial.SHOW))
                if b - a >= 1.0:  # sem tempo para ler, não entra
                    moved_tips.append((a, b, text, still))
            tips = moved_tips
        if tips:
            tutorial.tips_ass(tips, output_dir / f"clip_{index:02d}_dica.ass", vertical)
            copy_fonts(output_dir)
            graph = graph[:-3] + f"[plain];[plain]ass=clip_{index:02d}_dica.ass:fontsdir=.[v]"

        card = "" if vertical else str((look or {}).get("card") or "").strip()
        if card:  # vídeo longo: o nome do capítulo novo (export/cards.py)
            from .cards import card_ass
            card_ass(card, output_dir / f"clip_{index:02d}_capitulo.ass")
            copy_fonts(output_dir)
            graph = graph[:-3] + f"[bare];[bare]ass=clip_{index:02d}_capitulo.ass:fontsdir=.[v]"

        words = []
        if want_subtitles:
            if progress:
                progress(index, len(cuts), "Escrevendo a legenda")
            words = [(effects.moved(a, slow), effects.moved(b, slow), text) for a, b, text in _words(video, cut, notes)]
            for point in sorted(frozen, reverse=True):  # a fala depois da imagem parada vem mais tarde
                words = [(a + tutorial.FREEZE * (a >= point), b + tutorial.FREEZE * (b > point), text) for a, b, text in words]
        elif progress:
            progress(index, len(cuts), "Cortando")
        # O gancho vai no topo dos 3 primeiros segundos do trecho em que a luta começa.
        clip_hook = hook if vertical and index == hook_at and (hook or "").strip() else None
        if words or clip_hook:
            name = f"clip_{index:02d}.ass"
            subtitles_ass(words, output_dir / name, caption_top(width, height, shorts), clip_hook)
            copy_fonts(output_dir)
            graph = graph[:-3] + f"[raw];[raw]ass={name}:fontsdir=.[v]"

        sound = "loudnorm=I=-14:TP=-1.5:LRA=11"
        if fade_out and index == len(cuts):  # música cortada seco no fim fica estranha: some devagar
            sound += f",afade=t=out:st={max(0.0, cut.duration + effects.extra(look) - fade_out):.2f}:d={fade_out:.2f}"
        if frozen and has_audio:
            source = f"{effects.slow_audio(slow, cut.duration)};" if slow else \
                "[0:a]aresample=48000,aformat=channel_layouts=stereo[slow];"
            graph += f";{source}{tutorial.freeze_audio(frozen, '[slow]', '[still]')};[still]{sound}[a]"
            command += ["-filter_complex", graph, "-map", "[v]", "-map", "[a]"]
        elif slow and has_audio:
            graph += f";{effects.slow_audio(slow, cut.duration)};[slow]{sound}[a]"
            command += ["-filter_complex", graph, "-map", "[v]", "-map", "[a]"]
        else:
            command += ["-filter_complex", graph, "-map", "[v]", "-map", "0:a?", "-af", sound]
        command += ["-ar", "48000",
                    *(quality.DRAFT if draft else quality.FINAL),
                    # Mantém o fps da gravação (60 do OBS continua 60); acima de 60, limita em 60.
                    *(["-r", fps] if fps else ["-fpsmax", "60"]), "-movflags", "+faststart", str(path)]
        # Roda dentro da pasta dos cortes: o filtro da legenda recebe só o nome do arquivo, sem caminho.
        subprocess.run(command, check=True, cwd=output_dir)
        paths.append(path)
    return paths


def _words(video: Path, cut: Cut, notes: list[str] | None) -> list:
    try:
        from ..analysis.transcribe import transcribe_words
        return transcribe_words(video, cut.start, cut.end)
    except Exception as error:
        from ..log import problem
        problem("legenda", error, video=video.name)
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
