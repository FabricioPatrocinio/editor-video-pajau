"""Short vertical: layout, legenda na tela e prévia. Tudo local, sem IA.

A IA só manda o "focus" de cada trecho (onde está a ação), junto com o plano que ela já faz.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np

from .quality import SHORT_SIZE

SETTINGS_FILE = Path("data") / "shorts.json"
FONTS_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
LAYOUTS = {
    "Jogo em destaque": "jogo",
    "Câmera em cima, jogo embaixo": "camera",
}
AUTO = "detectar sozinho"
CORNERS = [AUTO, "inferior direito", "inferior esquerdo", "superior direito", "superior esquerdo"]
# zoom: 0 = vídeo inteiro (faixa no meio), 100 = tela cheia. follow = o recorte acompanha a ação.
DEFAULTS = {"layout": "jogo", "zoom": 35, "follow": True, "corner": AUTO, "camera_size": 25, "camera_height": 42,
            "subtitles": False, "punch": False, "smart": True, "aspect": "16:9"}
# aspect: o último formato escolhido na tela. smart: câmera inteligente (IA marca jogador e alvo), ligada por padrão desde 20/12/2026

W, H = SHORT_SIZE
TEXT_W, TEXT_H = 1080, 1920  # legenda e gancho são medidos neste tamanho e crescem junto com o vídeo
GAP_ZOOM = 30  # zoom da cena inteira, nos pedaços sem a câmera
# camera_height: quanto da altura do Short é da câmera (%). camera_size: largura dela na gravação, só se não for achada.
# A parte de baixo e a lateral direita ficam cobertas pelos botões do Shorts/TikTok/Reels.
SUBTITLE_BOTTOM_MARGIN = 560
SUBTITLE_SIDE_MARGIN = 140


def with_camera(video: str | Path, settings: dict, notes: list[str] | None = None) -> dict:
    """No layout câmera, acha as posições da câmera na gravação ("cameras"). Com um canto escolhido, usa só as de lá; se
    não achar nenhuma, recorta o canto pela largura que a pessoa marcou."""
    settings = _clean(settings)
    if settings["layout"] != "camera" or settings.get("cameras"):
        return settings
    from ..analysis.camera import camera_at, cameras_for
    corner, cameras = settings["corner"], cameras_for(video)
    if corner != AUTO:
        cameras = [c for c in cameras if ("direito" in corner) == (c["x"] + c["w"] / 2 > 0.5)
                   and ("inferior" in corner) == (c["y"] + c["h"] / 2 > 0.5)]
    if cameras:
        return {**settings, "cameras": cameras, "camera_found": True}
    if corner == AUTO:
        if notes is not None:
            notes.append("Não achei a câmera na gravação: mostrei a cena inteira. Se ela existe, escolha o canto no Pedido.")
        return settings
    width, height = video_size(video)
    x, y, w, h = camera_rect(width, height, corner, float(settings["camera_size"]))
    return {**settings, "cameras": camera_at(video, {"x": x / width, "y": y / height, "w": w / width, "h": h / height})}


def camera_moment(settings: dict, wanted: float) -> float:
    """Um segundo em que a câmera aparece, o mais perto do pedido: prévia de layout sem câmera não mostra nada."""
    seen = [t for camera in settings.get("cameras") or [] for t in camera["vista"]]
    return min(seen, key=lambda t: abs(t - wanted)) if seen else wanted


def _clean(data: dict) -> dict:
    data = dict(data)
    # Layouts antigos viram o "jogo" com o zoom equivalente.
    if data.get("layout") == "cheio":
        data.update(layout="jogo", zoom=100)
    elif data.get("layout") == "inteiro":
        data.update(layout="jogo", zoom=0)
    clean = {**DEFAULTS, **{k: v for k, v in data.items() if k in DEFAULTS}}
    for name in ("cameras", "camera_found"):  # achadas na gravação, não são configuração da pessoa
        if data.get(name):
            clean[name] = data[name]
    return clean


def load_settings() -> dict:
    try:
        return _clean(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save_settings(settings: dict) -> dict:
    settings = _clean(settings)
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    return settings


def video_size(video: str | Path) -> tuple[int, int]:
    ffprobe = shutil.which("ffprobe") or "ffprobe"
    out = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                          "-of", "csv=p=0", str(video)], capture_output=True, text=True, check=True).stdout
    width, height = out.strip().split(",")[:2]
    return int(width), int(height)


def _even(value: float) -> int:
    return max(2, int(value) // 2 * 2)


def track_action(video: str | Path, start: float, end: float, prior: float = 0.5, fps: int = 4) -> list[tuple[float, float]]:
    """Onde está o movimento na largura da tela, segundo a segundo (0 = esquerda, 1 = direita).

    Compara quadros pequenos (160 px, cinza) e acha o centro do que mudou. Roda no PC, sem IA.
    O resultado é suavizado para a "câmera" andar devagar, sem tremer.
    """
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    raw = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.5, end - start):.3f}",
                          "-i", str(video), "-vf", f"fps={fps}:round=up,scale=160:90,format=gray", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    frames = np.frombuffer(raw, dtype=np.uint8)
    if frames.size < 160 * 90 * 2:
        return [(0.0, prior)]
    frames = frames[: frames.size // (160 * 90) * 160 * 90].reshape(-1, 90, 160).astype(np.int16)
    columns = np.abs(np.diff(frames, axis=0)).sum(axis=1).astype(float)  # movimento por coluna
    positions = np.arange(160) / 159
    centers, last = [], prior
    for energy in columns:
        energy = np.where(energy > energy.mean(), energy - energy.mean(), 0)  # só o que se destaca
        if energy.sum() > 300:
            last = float((energy * positions).sum() / energy.sum())
        centers.append(0.7 * last + 0.3 * prior)  # a sugestão da IA segura o recorte quando o movimento é confuso
    window = fps * 2
    smooth = np.convolve(np.pad(centers, window // 2, mode="edge"), np.ones(window) / window, mode="valid")
    points = [(float(t), float(smooth[min(len(smooth) - 1, int(t * fps))])) for t in np.arange(0, len(smooth) / fps, 1.0)]
    # Limita a velocidade: no máximo 15% da largura por segundo.
    for i in range(1, len(points)):
        t, value = points[i]
        previous = points[i - 1][1]
        points[i] = (t, previous + max(-0.15, min(0.15, value - previous)))
    return points


def reaction_peaks(video: str | Path, start: float, end: float, max_peaks: int = 2) -> list[float]:
    """Momentos de reação (grito, explosão, risada): o volume dispara bem acima do normal do trecho.
    Devolve os segundos, contados do início do trecho. Só mede o áudio, no PC."""
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    raw = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", str(video),
                          "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True).stdout
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    window = 400  # 50 ms
    if samples.size < window * 40:
        return []
    rms = np.sqrt(np.convolve(samples[: samples.size // window * window].reshape(-1, window).__pow__(2).mean(axis=1),
                              np.ones(3) / 3, mode="same"))
    loud = 20 * np.log10(np.maximum(rms, 1e-5))
    base, spread = np.median(loud), loud.std()
    # Pico de verdade: bem acima do normal do trecho e alto de fato (não só um barulhinho num trecho calado).
    candidates = np.where((loud > base + max(6.0, 2.2 * spread)) & (loud > -28))[0]
    peaks: list[float] = []
    for index in candidates[np.argsort(loud[candidates])[::-1]]:
        moment = index * window / 8000
        if 0.6 <= moment <= (end - start) - 0.8 and all(abs(moment - p) >= 4 for p in peaks):
            peaks.append(round(float(moment), 2))
            if len(peaks) == max_peaks:
                break
    return sorted(peaks)


def punch_filter(peaks: list[float], strength: float = 0.14) -> str:
    """Zoom rápido (~14%) que entra e sai suave em volta de cada pico, centrado na tela."""
    if not peaks:
        return ""
    bump = "+".join(f"exp(-pow((t-{p:.2f})/0.22,2))" for p in peaks)
    zoom = f"(1+{strength}*({bump}))"
    return (f"scale=w='trunc(iw*{zoom}/2)*2':h='trunc(ih*{zoom}/2)*2':eval=frame:flags=bicubic,"
            f"crop={W}:{H},setsar=1")


def _crop_x(width: int, crop_w: int, focus: float, track: list[tuple[float, float]] | None,
            limits: tuple[int, int] | None = None) -> str:
    """Posição x do recorte: fixa no foco, ou uma expressão que anda junto com a ação."""
    low, high = limits or (0, width - crop_w)
    to_x = lambda center: int(max(low, min(high, center * width - crop_w / 2)))
    if not track or len(track) < 2 or max(c for _, c in track) - min(c for _, c in track) < 0.03:
        return str(to_x(track[0][1] if track else focus))
    xs = [(t, to_x(c)) for t, c in track]
    # Uma soma, e não um "se" dentro do outro: o FFmpeg recusa mais de 100 níveis (trecho de mais de 1 min e meio).
    steps = [f"({x1 - x0})*clip((t-{t0:.2f})/{t1 - t0:.2f},0,1)" for (t0, x0), (t1, x1) in zip(xs, xs[1:]) if x1 != x0]
    return "'" + "+".join([str(xs[0][1]), *steps]) + "'"


def _game_crop(width: int, height: int, aspect: float, focus: float, track=None, camera: dict | None = None) -> str:
    """Recorte da altura toda no formato pedido, centrado na ação. Com `camera`, desvia dela (já aparece em cima),
    desde que o centro da tela, onde fica a mira ou o personagem, continue no recorte."""
    crop_w = min(width, _even(height * aspect))
    limits = None
    if camera:
        left, right = int(camera["x"] * width), int((camera["x"] + camera["w"]) * width) + 1
        if camera["x"] + camera["w"] / 2 > 0.5 and 0 <= left - crop_w and left > 0.55 * width:
            limits = (0, left - crop_w)
        elif camera["x"] + camera["w"] / 2 <= 0.5 and right + crop_w <= width and right < 0.45 * width:
            limits = (right, width - crop_w)
    return f"crop={crop_w}:{height}:{_crop_x(width, crop_w, focus, track, limits)}:0"


def camera_rect(width: int, height: int, corner: str, size_pct: float) -> tuple[int, int, int, int]:
    """Onde a câmera está na live: canto + largura em % (câmeras costumam ser 16:9)."""
    cam_w = _even(width * max(10, min(60, size_pct)) / 100)
    cam_h = min(height, _even(cam_w * 9 / 16))
    x = width - cam_w if "direito" in corner else 0
    y = height - cam_h if "inferior" in corner else 0
    return x, y, cam_w, cam_h


def game_box(width: int, height: int, zoom: float) -> tuple[float, int]:
    """Formato do recorte do jogo e altura da faixa no Short, a partir do zoom (0 a 100)."""
    source = width / height
    aspect = source - max(0.0, min(1.0, zoom / 100)) * (source - W / H)
    return aspect, min(H, _even(W / aspect))


def camera_timeline(video: str | Path, start: float, end: float, settings: dict) -> list[tuple[float, float, dict | None]]:
    """Qual câmera está na tela em cada pedaço do trecho (None = nenhuma: abertura, pausa, imagem final)."""
    if settings["layout"] != "camera":
        return []
    if not settings.get("cameras"):
        return [(0.0, end - start, None)]
    from ..analysis.camera import timeline
    return [(a, b, None if index is None else settings["cameras"][index])
            for a, b, index in timeline(video, settings["cameras"], start, end)]


def _split_graph(width: int, height: int, settings: dict, box: dict, focus: float, track) -> str:
    """Câmera em cima, jogo embaixo."""
    x, y = _even(box["x"] * width) if box["x"] > 0 else 0, _even(box["y"] * height) if box["y"] > 0 else 0
    cam_w, cam_h = min(width - x, _even(box["w"] * width)), min(height - y, _even(box["h"] * height))
    # Recorta o centro da câmera no formato da faixa de cima, sem distorcer.
    strip = _even(H * max(20, min(60, float(settings["camera_height"]))) / 100)
    target = W / strip
    if cam_w / cam_h > target:
        new_w = _even(cam_h * target)
        x, cam_w = x + (cam_w - new_w) // 2, new_w
    else:
        new_h = _even(cam_w / target)
        y, cam_h = y + (cam_h - new_h) // 2, new_h
    game = _game_crop(width, height, W / (H - strip), focus, track, box)
    return (f"[0:v]split=2[c][g];[c]crop={cam_w}:{cam_h}:{x}:{y},scale={W}:{strip}:flags=lanczos,setsar=1[top];"
            f"[g]{game},scale={W}:{H - strip}:flags=lanczos,setsar=1[bot];[top][bot]vstack[v]")


def vertical_graph(width: int, height: int, settings: dict, focus: float = 0.5, track=None,
                   timeline: list[tuple[float, float, dict | None]] = ()) -> str:
    """Filtro do FFmpeg que sai em [v], no tamanho do Short (W x H), a partir de [0:v]. No layout câmera, `timeline` diz qual câmera está na
    tela em cada pedaço; onde não tem nenhuma, sai a cena inteira, sem a faixa de cima."""
    settings = _clean(settings)
    if settings["layout"] == "camera":
        looks: list[tuple[dict | None, list[str]]] = []
        for start, end, box in timeline or [(0.0, 0.0, None)]:
            when = next((times for other, times in looks if other is box), None)
            if when is None:
                when = []
                looks.append((box, when))
            when.append(f"gte(t,{start:.2f})*lt(t,{end:.2f})")
        if not any(box for box, _ in looks):  # "câmera" marcado sem webcam: o Short todo com o zoom de sempre
            return vertical_graph(width, height, {**settings, "layout": "jogo"}, focus, track)
        graphs =[_split_graph(width, height, settings, box, focus, track) if box else
                  vertical_graph(width, height, {**settings, "layout": "jogo", "zoom": GAP_ZOOM}, focus, track)
                  for box, _ in looks]
        if len(graphs) == 1:
            return graphs[0]
        # Um layout por situação, todos prontos ao mesmo tempo; cada um aparece na sua hora.
        parts = [f"[0:v]split={len(graphs)}" + "".join(f"[in{i}]" for i in range(len(graphs)))]
        for i, graph in enumerate(graphs):
            parts.append(re.sub(r"\[(?!0:v\])(\w+)\]", rf"[l{i}_\1]", graph).replace("[0:v]", f"[in{i}]"))
        current = "[l0_v]"
        for i in range(1, len(graphs)):
            out = "[v]" if i == len(graphs) - 1 else f"[o{i}]"
            parts.append(f"{current}[l{i}_v]overlay=0:0:enable='{'+'.join(looks[i][1])}'{out}")
            current = out
        return ";".join(parts)

    if track and len(track[0]) == 4:  # câmera inteligente (export/framing.py): segue, aproxima e abre a cena
        from .framing import graph
        return graph(track, width, W, H)
    aspect, box_h = game_box(width, height, float(settings["zoom"]))
    game = f"{_game_crop(width, height, aspect, focus, track)},scale={W}:{box_h}:flags=lanczos,setsar=1"
    if box_h >= H:
        return f"[0:v]{game}[v]"
    # Fundo: o próprio vídeo, desfocado e mais escuro (desfocar pequeno e ampliar é bem mais rápido).
    return (f"[0:v]split=2[a][b];[b]crop=iw*0.4:ih*0.6,scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
            f"boxblur=10:4,scale={W}:{H},eq=brightness=-0.3:saturation=0.6,setsar=1[bg];[a]{game}[fg];"
            f"[bg][fg]overlay=0:(H-h)/2[v]")


def _ass_time(seconds: float) -> str:
    centis = int(round(max(0.0, seconds) * 100))
    hours, rest = divmod(centis, 360000)
    minutes, rest = divmod(rest, 6000)
    return f"{hours}:{minutes:02d}:{rest // 100:02d}.{rest % 100:02d}"


def _chunks(words: list[tuple[float, float, str]], max_words: int = 3, max_chars: int = 16, gap: float = 0.6):
    """Agrupa as palavras em blocos curtos, que dão para ler de relance no celular."""
    chunk: list[tuple[float, float, str]] = []
    for word in words:
        too_long = len(" ".join(w[2] for w in chunk + [word])) > max_chars
        sentence_ended = bool(chunk) and chunk[-1][2][-1:] in ".?!,;:"
        if chunk and (len(chunk) >= max_words or too_long or sentence_ended or word[0] - chunk[-1][1] > gap):
            yield chunk
            chunk = []
        chunk.append(word)
    if chunk:
        yield chunk


CAPTION_FONT = "Archivo Black"
YELLOW_ASS = "&H4DE1FF&"  # amarelo em BGR, o formato do .ass


def caption_top(width: int, height: int, settings: dict) -> int | None:
    """Se sobra faixa escura embaixo do jogo, a legenda vai nela (mais legível). Senão, posição padrão."""
    settings = _clean(settings)
    if settings["layout"] != "jogo":
        return None
    _, box_h = game_box(width, height, float(settings["zoom"]))
    top = (H + box_h) * TEXT_H // (2 * H) + 30
    # A partir de ~1520 px os botões e o título do app cobrem a tela; uma linha de legenda tem ~110 px.
    return top if top <= 1400 else None


HOOK_SECONDS = 3.0
HOOK_TOP = 230  # abaixo dos ícones do app no topo e acima do jogo (com zoom até ~50)


def _hook_line(hook: str) -> str:
    """Gancho no topo: entra com um "pop", a última palavra em amarelo, e some devagar."""
    words = " ".join(hook.upper().split()).split()
    if len(words) > 1:
        words[-1] = f"{{\\c{YELLOW_ASS}}}{words[-1]}"
    effect = "{\\fad(120,350)\\fscx70\\fscy70\\t(0,160,\\fscx106\\fscy106)\\t(160,260,\\fscx100\\fscy100)}"
    return f"Dialogue: 1,{_ass_time(0)},{_ass_time(HOOK_SECONDS)},Gancho,,0,0,0,,{effect}{' '.join(words)}"


def subtitles_ass(words: list[tuple[float, float, str]], path: Path, top: int | None = None,
                  hook: str | None = None) -> Path:
    """Legenda .ass no estilo dos Shorts: blocos curtos que entram com um "pop", e a palavra
    falada fica amarela e maior. Com `hook`, mostra também o gancho no topo nos 3 primeiros segundos."""
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {TEXT_W}
PlayResY: {TEXT_H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Pajau,{CAPTION_FONT},88,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,1,0,1,8,4,{2 if top is None else 8},{SUBTITLE_SIDE_MARGIN},{SUBTITLE_SIDE_MARGIN},{SUBTITLE_BOTTOM_MARGIN if top is None else top},1
Style: Gancho,Anton,150,&H00FFFFFF,&H00FFFFFF,&H00000000,&HB4000000,0,0,0,0,100,100,1,0,1,10,6,8,80,80,{HOOK_TOP},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [_hook_line(hook)] if hook and hook.strip() else []
    for chunk in _chunks(words):
        chunk_end = max(chunk[-1][1], chunk[0][0] + 0.4)
        for index, (word_start, _, _) in enumerate(chunk):
            start = chunk[0][0] if index == 0 else word_start
            end = chunk[index + 1][0] if index + 1 < len(chunk) else chunk_end
            if end <= start:
                continue
            text = " ".join(
                f"{{\\c{YELLOW_ASS}\\fscx112\\fscy112}}{word.upper()}{{\\r}}" if i == index else word.upper()
                for i, (_, _, word) in enumerate(chunk)
            )
            pop = "{\\fscx80\\fscy80\\t(0,90,\\fscx100\\fscy100)}" if index == 0 else ""
            lines.append(f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Pajau,,0,0,0,,{pop}{text}")
    path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
    return path


def copy_fonts(folder: Path) -> None:
    """Põe as fontes do projeto ao lado da legenda (o FFmpeg as procura pela pasta)."""
    folder.mkdir(parents=True, exist_ok=True)
    for font in FONTS_DIR.glob("*.ttf"):
        target = folder / font.name
        if not target.exists():
            shutil.copy(font, target)


def preview_frame(video: str | Path, seconds: float, settings: dict, output: Path, focus: float = 0.5) -> Path:
    """Uma foto de como o Short vai ficar, para conferir o layout antes de gerar."""
    width, height = video_size(video)
    settings = with_camera(video, settings)
    track, timeline = None, camera_timeline(video, seconds, seconds + 0.6, settings)[:1]
    if settings["follow"]:
        # Mede o movimento nos 3 segundos antes da foto, como no vídeo de verdade.
        points = track_action(video, max(0.0, seconds - 3), seconds, focus)
        track = [(0.0, points[-1][1])]
    output.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    subprocess.run([ffmpeg, "-y", "-v", "error", "-ss", f"{max(0.0, seconds):.2f}", "-i", str(video),
                    "-filter_complex", vertical_graph(width, height, settings, focus, track, timeline), "-map", "[v]",
                    "-frames:v", "1", "-q:v", "3", str(output)], check=True)
    return output


def preview_clip(video: str | Path, start: float, end: float, settings: dict, focus: float, output: Path,
                 look: dict | None = None) -> Path:
    """Prévia do trecho como ele fica no Short: vertical, com o layout, o zoom e o enquadramento de verdade.
    Sem legenda e gancho, que entram só ao gerar."""
    if output.exists():
        return output
    output.parent.mkdir(parents=True, exist_ok=True)
    width, height = video_size(video)
    settings = with_camera(video, settings)
    track = track_action(video, start, end, focus) if settings["follow"] else None
    graph = vertical_graph(width, height, settings, focus, track, camera_timeline(video, start, end, settings))[:-3] + "[full];[full]scale=540:960[v]"
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    from .transitions import preview_graph
    subprocess.run([ffmpeg, "-y", "-v", "error", "-ss", f"{start:.2f}", "-t", f"{end - start:.2f}", "-i", str(video),
                    *preview_graph(video, graph, {**(look or {}), "start": start, "end": end}, (540, 960)),
                    "-c:v", "libx264", "-preset", "ultrafast",
                    "-crf", "27", "-fpsmax", "30", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(output)],
                   check=True)
    return output
