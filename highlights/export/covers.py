"""Capas no estilo das miniaturas de jogos: zoom na ação, cores vivas, vinheta e texto enorme inclinado.

Tudo é desenhado no seu PC. A IA só diz qual cena usar, o texto, o lado do texto, a cor e a fonte.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

SIZES = {"16:9": (1920, 1080), "9:16": (1080, 1920)}  # o YouTube aceita até 50 MB: capa nítida até em TV
FONTS_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
FONTS = {"anton": "Anton-Regular.ttf", "luckiest": "LuckiestGuy-Regular.ttf", "bangers": "Bangers-Regular.ttf"}
FONT_NAMES = {"anton": "Impacto", "luckiest": "Divertida", "bangers": "Quadrinho"}
COLORS = {"amarelo": (255, 214, 0), "laranja": (255, 122, 26), "ciano": (0, 229, 255), "vermelho": (255, 59, 48),
          "verde": (166, 255, 0), "rosa": (255, 64, 160)}
SIDES = ("esquerda", "direita", "baixo")
WHITE, BLACK = (255, 255, 255), (0, 0, 0)
STYLE_DEFAULTS = {"font": "anton", "color": "amarelo", "side": "direita", "focus": 0.5, "level": "meio"}
HEIGHTS = {"alto": 0.32, "meio": 0.49, "baixo": 0.62}  # (antigo) centro do texto no Short
# Fora do recorte: a faixa de cima (cronômetro, barra de vida) e a de baixo (legenda do jogo, interface).
HUD_TOP, HUD_BOTTOM = 0.12, 0.12
# Capa de Short (avaliação de 20/12/2026): o recorte de 1/4 da largura ampliado 2,3x deixava o personagem cortado e
# borrado. Agora é uma faixa quase horizontal (metade da largura) com o próprio quadro desfocado em volta, e o texto
# fica acima da faixa, nunca em cima do personagem.
BAND_W = 0.42          # quanto da largura do quadro entra na faixa (mais zoom no personagem)
BAND_TOP = 0.30        # onde a faixa começa; ela vai até ~0,85 da altura (sem fundo morto embaixo)
ZOOM_16_9 = 1.2        # capa de vídeo longo: zoom no assunto, sem a interface do jogo


def _crop_box(photo_w: int, photo_h: int, aspect: str, focus: float) -> tuple[float, float, float, float]:
    """O recorte da foto (x, y, largura, altura) para a capa: centrado no assunto, sem a interface do jogo nas bordas."""
    width, height = SIZES.get(aspect, SIZES["16:9"])
    top, crop_h = photo_h * HUD_TOP, photo_h * (1 - HUD_TOP - HUD_BOTTOM)
    if aspect == "9:16":
        crop_w = min(photo_w, photo_w * BAND_W)
    else:
        crop_h = min(photo_h, photo_h / ZOOM_16_9)
        top = (photo_h - crop_h) * 0.55  # um pouco mais de baixo: o cronômetro e a vida ficam no alto
        crop_w = min(photo_w, crop_h * width / height)
    x = max(0.0, min(photo_w - crop_w, focus * photo_w - crop_w / 2))
    return x, top, crop_w, crop_h


def subject(frame: Path, aspect: str, video: str | Path | None = None, seconds: float | None = None) -> dict:
    """Onde está a ação na foto, sem IA: o que se mexe em volta daquele segundo (o golpe, o personagem) somado ao que tem
    mais contraste e cor, fora da faixa da interface. Diz o foco do recorte e, no Short, se o texto vai no alto ou embaixo,
    para não cobrir o assunto. {"focus": 0 a 1, "level": "alto" | "baixo"}."""
    import numpy as np
    small = (160, 90)
    with Image.open(frame) as photo:
        still = photo.convert("RGB").resize(small, Image.BILINEAR)
        ratio = photo.width / photo.height
    rgb = np.asarray(still, dtype=float) / 255
    gray = rgb.mean(axis=2)
    edges = np.abs(np.diff(gray, axis=0, prepend=gray[:1])) + np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
    energy = edges * (0.4 + rgb.max(axis=2) - rgb.min(axis=2))  # borda colorida: golpe, brilho, personagem
    energy = energy / (energy.sum() or 1)
    if video is not None and seconds is not None:
        motion = _motion(video, seconds, small)
        if motion is not None and motion.sum() > 0:
            energy = 0.5 * energy + 0.5 * motion / motion.sum()
    # Em jogo em terceira pessoa a câmera deixa o personagem perto do meio: o que está na beirada só ganha se for muito
    # mais forte (câmera girando faz o cenário inteiro "se mexer").
    across = np.exp(-(((np.arange(small[0]) + 0.5) / small[0] - 0.5) ** 2) / (2 * 0.22 ** 2))
    energy = energy * across[None, :]
    top, bottom = int(small[1] * HUD_TOP), int(small[1] * (1 - HUD_BOTTOM))
    energy[:top], energy[bottom:] = 0, 0
    share = _crop_box(int(ratio * 1000), 1000, aspect, 0.5)[2] / (ratio * 1000)  # quanto da largura o recorte mostra
    window = max(1, min(small[0], int(round(share * small[0]))))
    columns = energy.sum(axis=0)
    sums = np.convolve(columns, np.ones(window), mode="valid")
    left = int(np.argmax(sums)) if sums.size else 0
    inside = columns[left:left + window]
    center = (left + (inside * np.arange(window)).sum() / inside.sum()) if inside.sum() > 0 else left + window / 2
    rows = energy[:, left:left + window].sum(axis=1)
    middle = (rows * np.arange(small[1])).sum() / rows.sum() if rows.sum() > 0 else small[1] / 2
    place = (middle - top) / max(1, bottom - top)  # 0 = topo do recorte, 1 = pé
    return {"focus": round(float(center / small[0]), 3), "level": "baixo" if place < 0.42 else "alto"}


def _motion(video: str | Path, seconds: float, size: tuple[int, int]):
    """Quanto cada ponto da tela muda em volta do segundo (±0,5 s): o que se mexe é a ação."""
    import numpy as np
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    try:
        raw = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{max(0.0, seconds - 0.5):.2f}", "-t", "1", "-i", str(video),
                              "-vf", f"fps=8,scale={size[0]}:{size[1]},format=gray", "-f", "rawvideo", "-"],
                             capture_output=True, check=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    count = len(raw) // (size[0] * size[1])
    if count < 2:
        return None
    frames = np.frombuffer(raw[: count * size[0] * size[1]], dtype=np.uint8).reshape(count, size[1], size[0]).astype(float)
    change = np.abs(np.diff(frames, axis=0)).mean(axis=0)
    return np.where(change > change.mean(), change - change.mean(), 0.0)


# Japonês: as fontes do jogo não têm, então usa a do sistema (Yu Gothic no Windows, Noto no Linux).
JAPANESE_FONTS = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / name for name in ("YuGothB.ttc", "meiryob.ttc", "msgothic.ttc")] + \
    [Path("/usr/share/fonts/opentype/noto") / name for name in ("NotoSansCJK-Bold.ttc", "NotoSerifCJK-Bold.ttc")]


def japanese_font(size: int) -> ImageFont.FreeTypeFont | None:
    found = next((path for path in JAPANESE_FONTS if path.exists()), None)
    return ImageFont.truetype(str(found), size) if found else None


def _font(size: int, name: str = "anton") -> ImageFont.FreeTypeFont:
    path = FONTS_DIR / FONTS.get(name, FONTS["anton"])
    return ImageFont.truetype(str(path), size) if path.exists() else ImageFont.load_default(size)


def grab_frame(video: str | Path, seconds: float, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    subprocess.run([ffmpeg, "-y", "-v", "error", "-ss", f"{max(0.0, seconds):.2f}", "-i", str(video),
                    "-frames:v", "1", "-q:v", "2", str(path)], check=True)
    return path


def _lines(text: str) -> list[str]:
    """Até 2 linhas equilibradas: capa boa tem pouco texto e bem grande."""
    words = text.upper().split()
    if len(words) <= 2:
        return [" ".join(words)] if len(" ".join(words)) <= 12 or len(words) == 1 else words
    best = min(range(1, len(words)), key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))))
    return [" ".join(words[:best]), " ".join(words[best:])]


def _marked(text: str) -> dict[int, set[int]]:
    """As palavras entre asteriscos ("Benkei *caiu*") ganham a cor: {linha: {posições na linha}}."""
    words, hot = " ".join(text.split()).split(), set()
    inside = False
    for index, word in enumerate(words):
        starts, ends = word.startswith("*"), word.endswith("*") and len(word.strip("*")) > 0
        if starts or inside:
            hot.add(index)
        inside = (inside or starts) and not ends
    found, position = {}, 0
    for number, line in enumerate(_lines(" ".join(text.replace("*", "").split()))):
        size = len(line.split())
        found[number] = {i - position for i in hot if position <= i < position + size}
        position += size
    return {n: s for n, s in found.items() if s}


def _hue(rgb) -> tuple[float, float]:
    import colorsys
    hue, _, saturation = colorsys.rgb_to_hls(*(c / 255 for c in rgb))
    return hue, saturation


def readable(color: str, behind: Image.Image, avoid: list[str] | tuple = ()) -> str:
    """A cor escolhida, a não ser que ela se perca no fundo (vermelho sobre fogo, ciano sobre céu): aí a mais diferente.
    `avoid`: cores das últimas capas do jogo, que a troca evita; se nenhuma outra for legível, a legibilidade ganha."""
    pixels = np.asarray(behind.convert("RGB").resize((48, 24)), dtype=float).reshape(-1, 3)
    vivid = pixels[(pixels.max(axis=1) - pixels.min(axis=1)) > 60]
    if len(vivid) < len(pixels) * 0.15:  # fundo apagado ou escuro: qualquer cor viva aparece
        return color if color in COLORS else "amarelo"
    hue, _ = _hue(vivid.mean(axis=0))
    gap = lambda name: min(abs(_hue(COLORS[name])[0] - hue), 1 - abs(_hue(COLORS[name])[0] - hue))
    if color in COLORS and gap(color) >= 0.12:
        return color
    fresh = [name for name in COLORS if name not in avoid]
    best = max(fresh, key=gap) if fresh else None
    return best if best and gap(best) >= 0.12 else max(COLORS, key=gap)


def _grade(image: Image.Image) -> Image.Image:
    """Cores mais vivas, com menos força em foto que já é clara ou colorida (senão a ação vira um borrão estourado)."""
    small = np.asarray(image.resize((64, 64)), dtype=float)
    busy = min(1.0, (small.mean() / 255) + (small.max(axis=2) - small.min(axis=2)).mean() / 255)
    image = ImageEnhance.Contrast(image).enhance(1.16 - 0.12 * busy)
    image = ImageEnhance.Color(image).enhance(1.2 - 0.2 * busy)
    image = ImageEnhance.Brightness(image).enhance(1.1 - 0.1 * busy)
    return image.filter(ImageFilter.UnsharpMask(radius=1.5, percent=60, threshold=3))


def _shade(width: int, height: int, side: str, middle: float = 0.49) -> Image.Image:
    """Máscara escura: vinheta nas bordas + degradê do lado onde vai o texto."""
    y, x = np.ogrid[:height, :width]
    distance = np.sqrt(((x - width / 2) / (width / 2)) ** 2 + ((y - height / 2) / (height / 2)) ** 2)
    mask = np.clip((distance - 0.55) / 0.75, 0, 1) * 160
    if side == "esquerda":
        mask = np.maximum(mask, np.clip(1 - x / (width * 0.45), 0, 1) * 165)
    elif side == "direita":
        mask = np.maximum(mask, np.clip((x - width * 0.55) / (width * 0.45), 0, 1) * 165)
    elif side == "meio":  # Short: faixa escura no meio, onde vai o texto
        mask = np.maximum(mask, np.clip(1 - np.abs(y - height * middle) / (height * 0.2), 0, 1) * 150)
        mask = np.maximum(mask, np.clip(1 - y / (height * 0.14), 0, 1) * 170)  # topo, para o nome do jogo
    else:
        mask = np.maximum(mask, np.clip((y - height * 0.45) / (height * 0.55), 0, 1) * 210)
    return Image.fromarray(np.broadcast_to(mask, (height, width)).astype("uint8"))


def _pill(image: Image.Image, text: str, left: float | None, top: float, size: int, fill, color=WHITE,
          line=None, outline=None) -> tuple[float, float, float, float]:
    """Etiqueta com o texto centrado pela TINTA (a altura real das letras, não a da fonte): cada fonte cai no mesmo
    lugar e a margem de cima é igual à de baixo. `left` None: centrada na largura. Devolve a caixa."""
    draw = ImageDraw.Draw(image, "RGBA")
    fnt = _font(size)
    x0, y0, x1, y1 = fnt.getbbox(text)
    pad_x, pad_y = size * 0.35, size * 0.22
    w, h = x1 - x0 + 2 * pad_x, y1 - y0 + 2 * pad_y
    left = (image.width - w) / 2 if left is None else left
    box = (left, top, left + w, top + h)
    draw.rounded_rectangle(box, radius=int(size * 0.18), fill=fill, outline=outline,
                           width=max(3, size // 14) if outline else 0)
    if line:
        draw.rectangle((box[0] + pad_x * 0.5, box[3] + size * 0.06, box[2] - pad_x * 0.5, box[3] + size * 0.14), fill=line)
    draw.text((left + pad_x - x0, top + pad_y - y0), text, font=fnt, fill=color)
    return box


def _game_tag(image: Image.Image, game: str, accent) -> float:
    """Nome curto do jogo no topo do Short ("ONIMUSHA", não o nome inteiro): legível na prateleira de Shorts.
    Devolve onde a etiqueta termina."""
    from .series import short_name
    width, height = image.size
    name = short_name(game).upper()
    size = int(height * 0.034)
    while _font(size).getlength(name) > width * 0.7 and size > 20:
        size -= 2
    return _pill(image, name, None, height * 0.045, size, (0, 0, 0, 190), WHITE, line=accent)[3] + size * 0.14


def _badge(image: Image.Image, text: str, side: str, accent) -> None:
    """Etiqueta da série no topo, do lado do texto: quem acompanha acha a próxima parte de olho."""
    width, height = image.size
    size = int(height * 0.075)
    fnt = _font(size)
    x0, _, x1, _ = fnt.getbbox(text)
    w = x1 - x0 + 2 * size * 0.35
    left = {"esquerda": width * 0.05, "direita": width * 0.95 - w}.get(side)
    _pill(image, text, left, height * 0.06, size, accent, BLACK, outline=BLACK)


def _short_canvas(photo: Image.Image, focus: float) -> tuple[Image.Image, int, int]:
    """Capa de Short: a cena numa faixa quase horizontal (metade da largura, sem a interface) sobre o próprio quadro
    desfocado e escuro. Devolve a imagem, onde a faixa começa e onde termina."""
    width, height = SIZES["9:16"]
    x, y, crop_w, crop_h = _crop_box(photo.width, photo.height, "9:16", focus)
    piece = photo.crop((int(x), int(y), int(x + crop_w), int(y + crop_h)))
    band_h = min(int(height * 0.56), int(width * crop_h / crop_w))
    if band_h < height * 0.5:  # quadro largo: corta um pouco das laterais para a faixa ficar alta
        keep = crop_h * width / (height * 0.5)
        x, crop_w = x + (crop_w - keep) / 2, keep
        piece = photo.crop((int(x), int(y), int(x + crop_w), int(y + crop_h)))
        band_h = int(height * 0.5)
    band = _grade(piece.resize((width, band_h), Image.LANCZOS))
    back = piece.resize((width // 4, height // 4)).filter(ImageFilter.GaussianBlur(10)).resize((width, height), Image.BILINEAR)
    back = ImageEnhance.Brightness(back).enhance(0.45)
    top = int(height * BAND_TOP)
    back.paste(band, (0, top))
    return back, top, top + band_h


def render_cover(frame: Path, text: str, output: Path, aspect: str = "16:9", font: str = "anton",
                 color: str = "amarelo", side: str = "direita", focus: float = 0.5, game: str = "",
                 sub: list[tuple[str, str]] = (), badge: str = "", level: str = "meio", avoid: list[str] | tuple = (),
                 info: dict | None = None) -> Path:
    """`sub`: linhas menores embaixo do texto, [(texto, "pt", "en" ou "ja")]. `badge`: etiqueta no topo (a parte da série).
    `avoid`: cores a evitar se `readable()` precisar trocar. `info` recebe "shown": a cor que saiu de fato na imagem.
    `level`: mantido por compatibilidade (o texto do Short agora fica sempre acima da faixa)."""
    bare = not text.replace("*", "").strip() and not sub and not badge  # capa sem texto: nem o nome do jogo, nem a sombra
    width, height = SIZES.get(aspect, SIZES["16:9"])
    side = side if side in SIDES else "direita"
    photo = Image.open(frame).convert("RGB")
    if aspect == "9:16":
        # A cena numa faixa no meio; o texto vai acima dela (nunca em cima do personagem) e o quarto de baixo fica
        # livre para o título e as views que o YouTube escreve no feed.
        side = "meio"
        image, band_top, _ = _short_canvas(photo, focus)
    else:
        x, y, crop_w, crop_h = _crop_box(photo.width, photo.height, aspect, focus)
        where = (focus * photo.width - x) / crop_w  # onde fica o assunto na capa (0 = esquerda)
        if side == "direita" and where > 0.56:  # o texto nunca em cima do personagem: vai para o outro lado
            side = "esquerda"
        elif side == "esquerda" and where < 0.44:
            side = "direita"
        image = _grade(photo.crop((int(x), int(y), int(x + crop_w), int(y + crop_h))).resize((width, height), Image.LANCZOS))
        if not bare:
            image = Image.composite(Image.new("RGB", (width, height), BLACK), image, _shade(width, height, side))

    marked = _marked(text)
    lines = _lines(" ".join(text.replace("*", "").split()))
    accent = COLORS.get(color, COLORS["amarelo"])
    if lines and lines[0]:
        layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        if aspect == "9:16":
            area_top, area_bottom = height * 0.115, band_top - height * 0.02
            box_w, size = width * 0.86, int(height * 0.1)
            font = "anton"  # no Short, sempre a mesma fonte (marca do canal)
        else:
            area_top = height * (0.205 if badge and side != "baixo" else 0.08)  # abaixo da etiqueta da parte
            area_bottom = height * 0.92
            box_w = width * {"baixo": 0.72}.get(side, 0.48)  # "baixo" não invade o canto do tempo do vídeo
            size = int(height * 0.24)
        box_h = area_bottom - area_top
        subs = lambda big: [(t, japanese_font(int(big * 0.34)) if kind == "ja" else _font(int(big * 0.34), font), kind)
                            for t, kind in sub if t and (kind != "ja" or japanese_font(10))]
        sub_h = lambda big: int(big * 0.34 * 1.3) * len(subs(big))
        ink = lambda fnt, line: fnt.getbbox(line)
        gap = lambda big: big * 0.1
        block_h = lambda fnt, big: sum(ink(fnt, l)[3] - ink(fnt, l)[1] for l in lines) + gap(big) * (len(lines) - 1) + sub_h(big)
        while size > 40:
            fnt = _font(size, font)
            wide = max([ink(fnt, l)[2] - ink(fnt, l)[0] for l in lines] + [draw.textlength(t, font=f) for t, f, _ in subs(size)])
            if wide <= box_w and block_h(fnt, size) + size * 0.1 <= (box_h if aspect == "9:16" else box_h * 0.62):
                break
            size = int(size * 0.94)
        fnt = _font(size, font)
        block = block_h(fnt, size)
        if aspect == "9:16":
            top = area_top + (box_h - block) / 2
        else:
            top = {"baixo": height * 0.88 - block}.get(side, area_top)  # ao lado: no terço de cima, longe da ação
        stroke = max(4, size // 9)

        def place(line: str, fnt_) -> float:
            x0, _, x1, _ = ink(fnt_, line)
            return {"esquerda": width * 0.05 - x0, "direita": width * 0.95 - x1}.get(side, (width - (x1 - x0)) / 2 - x0)

        lefts = [place(l, fnt) for l in lines]
        behind = image.crop((int(max(0, min(lefts))), int(top), int(min(width, min(lefts) + box_w)), int(min(height, top + block))))
        shown = readable(color, behind, avoid)
        accent = COLORS[shown]
        if info is not None:
            info["shown"] = shown
        hot = marked or {len(lines) - 1: set(range(len(lines[-1].split())))}  # sem destaque marcado: a última linha
        y = top
        for number, line in enumerate(lines):
            _, y0, _, y1 = ink(fnt, line)
            left, space, draw_y = lefts[number], draw.textlength(" ", font=fnt), y - y0
            for index, word in enumerate(line.split()):
                fill = accent if index in hot.get(number, set()) else WHITE
                # Sombra deslocada para o texto "saltar" da imagem.
                draw.text((left + stroke * 0.8, draw_y + stroke * 1.3), word, font=fnt, fill=BLACK, stroke_width=stroke,
                          stroke_fill=BLACK)
                draw.text((left, draw_y), word, font=fnt, fill=fill, stroke_width=stroke, stroke_fill=BLACK)
                left += draw.textlength(word, font=fnt) + space
            y += (y1 - y0) + gap(size)
        y += size * 0.02
        for line, small, kind in subs(size):
            x0, y0, x1, _ = small.getbbox(line)
            left = {"esquerda": width * 0.05 - x0, "direita": width * 0.95 - x1}.get(side, (width - (x1 - x0)) / 2 - x0)
            draw.text((left, y - y0), line, font=small, fill=accent if kind == "pt" else WHITE,  # o modo ganha a cor
                      stroke_width=max(3, small.size // 8), stroke_fill=BLACK)
            y += int(size * 0.34 * 1.3)
        image.paste(layer, (0, 0), layer)
    if badge:
        _badge(image, badge, side, accent)
    if aspect == "9:16" and game.strip() and not bare:
        _game_tag(image, game.strip(), accent)

    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, "JPEG", quality=92)
    return output


def _scene_time(seconds, items: list[dict]) -> float:
    """Usa o segundo da IA se ele cair num trecho do vídeo; senão, o meio do primeiro trecho."""
    try:
        seconds = float(seconds)
    except (TypeError, ValueError):
        seconds = -1.0
    if any(item["start"] <= seconds <= item["end"] for item in items):
        return seconds
    return (items[0]["start"] + items[0]["end"]) / 2 if items else 0.0


def sharpest_near(video: str | Path, seconds: float, items: list[dict], window: float = 1.5) -> float:
    """A IA aponta o segundo vendo fotos pequenas; aqui o PC olha em volta (±1,5 s, dentro do trecho)
    e fica com o quadro mais nítido e forte, para a capa não sair borrada. Sem IA."""
    import tempfile
    import numpy as np
    item = next((i for i in items if i["start"] <= seconds <= i["end"]), None)
    low = max(item["start"] if item else 0.0, seconds - window)
    high = min(item["end"] if item else seconds + window, seconds + window)
    if high - low < 0.5:
        return seconds
    with tempfile.TemporaryDirectory() as tmp:
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        subprocess.run([ffmpeg, "-v", "error", "-ss", f"{low:.2f}", "-t", f"{high - low:.2f}", "-i", str(video),
                        "-vf", "fps=4:round=up,scale=320:-2", "-q:v", "4", f"{tmp}/q-%02d.jpg"], check=True)
        frames = sorted(Path(tmp).glob("q-*.jpg"))
        if not frames:
            return seconds
        data = [_frame_scores(path) for path in frames]
    rank = lambda values: np.argsort(np.argsort(values)) / max(1, len(values) - 1)
    sharp, color, contrast = (rank(np.array([d[i] for d in data])) for i in range(3))
    # Escuro demais ou estourado de branco (o clarão do golpe) não serve de capa.
    scores = [0.5 * sharp[i] + 0.25 * color[i] + 0.25 * contrast[i] - max(0.0, 50 - d[3]) / 25 - max(0.0, d[3] - 150) / 25
              for i, d in enumerate(data)]
    return low + int(np.argmax(scores)) / 4


def _style(idea: dict) -> dict:
    style = {**STYLE_DEFAULTS, **{k: idea[k] for k in STYLE_DEFAULTS if idea.get(k) is not None}}
    style["font"] = style["font"] if style["font"] in FONTS else "anton"
    style["color"] = style["color"] if style["color"] in COLORS else "amarelo"
    style["side"] = style["side"] if style["side"] in SIDES else "direita"
    try:
        style["focus"] = max(0.0, min(1.0, float(style["focus"])))
    except (TypeError, ValueError):
        style["focus"] = 0.5
    style["level"] = style["level"] if style["level"] in HEIGHTS else "meio"
    return style


def focus_range(frame: Path, aspect: str) -> tuple[float, float]:
    """Até onde o recorte anda para cada lado (o mesmo cálculo de render_cover): fora disso, mover não muda nada."""
    width, height = SIZES.get(aspect, SIZES["16:9"])
    with Image.open(frame) as photo:
        half = _crop_box(photo.width, photo.height, aspect, 0.5)[2] / 2 / photo.width
    return round(half, 3), round(1 - half, 3)


def series_extras(serie: dict | None) -> dict:
    """O que a capa de live de zeramento leva além do texto (export/series.py guarda em "serie")."""
    if not serie:
        return {}
    mode = re.sub(r"^modo\s+", "", str(serie.get("modo", "")).strip(), flags=re.I)
    sub = [(f"MODO {mode.upper()}" if mode else "", "pt"), (serie.get("ingles", ""), "en"), (serie.get("japones", ""), "ja")]
    return {"sub": [line for line in sub if line[0]], "badge": serie.get("etiqueta", "")}


def text_side(side: str, focus: float) -> str:
    """Texto do lado oposto ao assunto medido na gravação: a IA escolhe o lado vendo foto pequena e às vezes põe o
    texto em cima do personagem. Assunto no meio: mantém o que a IA pediu."""
    if side == "esquerda" and focus < 0.42:
        return "direita"
    if side == "direita" and focus > 0.58:
        return "esquerda"
    return side


def _plain_game(game: str) -> str:
    return " ".join((game or "").lower().split())


def recent_colors(folder: Path, game: str, aspect: str, count: int = 2) -> list[str]:
    """A cor que saiu de fato na capa escolhida dos últimos cortes do mesmo jogo e formato (#64), da mais nova para a
    mais velha. Conta os cortes do lote que ainda não foram publicados: cada um já gravou o seu capas.json."""
    found = []
    for path in folder.resolve().parent.parent.glob("*/capas/capas.json"):
        if path.parent == folder.resolve():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            cover = data["covers"][int(data.get("selected", 1)) - 1]
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            continue
        if _plain_game(data.get("jogo", "")) != _plain_game(game) or data.get("aspect") != aspect:
            continue
        if not str(cover.get("text", "")).replace("*", "").strip():  # capa sem texto não mostra cor
            continue
        color = cover.get("shown") or cover.get("color")
        if color not in COLORS:
            continue
        try:
            when = datetime.fromisoformat(data["feita"]).timestamp()
        except (KeyError, TypeError, ValueError):  # capas de antes do #64: vale a hora do arquivo
            when = path.stat().st_mtime
        found.append((when, color))
    found.sort(reverse=True)
    return [color for _, color in found[:count]]


def make_covers(video: str | Path, ideas: list[dict], items: list[dict], folder: Path, aspect: str,
                game: str = "", serie: dict | None = None) -> list[dict]:
    """Gera até 3 capas. Sem ideias da IA, usa o meio dos primeiros trechos com o nome do capítulo."""
    if not ideas:
        ideas = [{"time": (i["start"] + i["end"]) / 2, "text": i.get("chapter", ""), "why": i.get("reason", "")}
                 for i in items[:3]]
    from .cover_styles import next_color, profile
    look = profile(game)  # sem fonte escolhida, vale a do público do jogo
    avoid = [] if serie else recent_colors(folder, game, aspect)  # capa de live: a série mantém a mesma cor de propósito
    fresh = next_color(game, avoid)
    # A cor nunca repete as 2 últimas do jogo: a IA é avisada, mas quem confere é o código.
    ideas = [{"font": look["fonte"], **{k: v for k, v in idea.items() if v is not None}} for idea in ideas]
    ideas = [{**idea, "color": idea["color"] if idea.get("color") in COLORS and idea["color"] not in avoid else fresh}
             for idea in ideas]
    covers = []
    for number, idea in enumerate(ideas[:3], 1):
        # A foto que a IA viu é a que vale; só procura um quadro mais nítido bem colado nela.
        seconds = sharpest_near(video, _scene_time(idea.get("time"), items), items, 0.3 if idea.get("seen") else 1.5)
        frame = grab_frame(video, seconds, folder / f"cena-{number}.jpg")
        # O foco da IA é um palpite em foto pequena: o recorte segue a ação medida na gravação, e no Short o texto vai
        # onde não cobre o assunto (a não ser que a IA tenha escolhido a altura).
        found = subject(frame, aspect, video, seconds)
        style = _style({**idea, "focus": found["focus"], **({"level": found["level"]} if aspect == "9:16" and
                                                           not idea.get("level") else {})})
        if aspect != "9:16":
            style["side"] = text_side(style["side"], found["focus"])
        info: dict = {}
        path = render_cover(frame, str(idea.get("text", "")), folder / f"capa-{number}.jpg", aspect, game=game,
                            avoid=avoid, info=info, **series_extras(serie), **style)
        covers.append({"path": str(path), "frame": str(frame), "time": seconds, "text": str(idea.get("text", "")),
                       "why": str(idea.get("why", "")), **style, **info})
    _save(folder, {"aspect": aspect, "jogo": game.strip(), "feita": datetime.now().isoformat(timespec="seconds"),
                   "covers": covers, **({"serie": serie} if serie else {})})
    return covers


LOCK = threading.RLock()  # cliques seguidos na tela (cor, fonte, texto) mexem nas capas um de cada vez
BACKUP = "capas-anterior.json"


def _save(folder: Path, data: dict) -> None:
    """Grava inteiro ou nada (arquivo novo trocado de uma vez) e guarda a versão boa anterior."""
    with LOCK:
        path, temporary = folder / "capas.json", folder / "capas.json.novo"
        try:
            json.loads(path.read_text(encoding="utf-8"))
            shutil.copyfile(path, folder / BACKUP)
        except (OSError, ValueError):
            pass
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, path)


def _salvage(text: str, folder: Path) -> dict:
    """Remonta as capas de um capas.json estragado (duas gravações misturadas): cada capa começa no "frame" da cena-N."""
    covers = {}
    for part in re.split(r'"frame":\s*', text)[1:]:
        found = re.match(r'"[^"]*cena-(\d)\.jpg"', part)
        if not found:
            continue
        number = int(found[1])
        fields = {}
        for key, value in re.findall(r'"(\w+)":\s*("(?:[^"\\]|\\.)*"|-?[\d.]+|true|false|null)', part):
            if key == "path":  # começo da próxima capa
                break
            if key in fields:
                continue
            try:
                fields[key] = json.loads(value)
            except ValueError:
                pass
        covers[number] = fields
    aspect = re.search(r'"aspect":\s*"([^"]+)"', text)
    found = []
    for number in range(1, 4):
        frame, path = folder / f"cena-{number}.jpg", folder / f"capa-{number}.jpg"
        if frame.exists() and path.exists():
            idea = covers.get(number, {})
            found.append({"path": str(path), "frame": str(frame), "time": idea.get("time", 0.0),
                          "text": str(idea.get("text", "")), "why": str(idea.get("why", "")), **_style(idea)})
    return {"aspect": aspect[1] if aspect else "16:9", "covers": found, "selected": 1}


def load_covers(folder: Path) -> dict:
    """As capas do corte. Se o arquivo estragou, usa a versão anterior ou remonta pelo que sobrou, e conserta."""
    with LOCK:
        try:
            return json.loads((folder / "capas.json").read_text(encoding="utf-8"))
        except OSError:
            return {"aspect": "16:9", "covers": []}
        except ValueError:
            pass
        try:
            data = json.loads((folder / BACKUP).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = _salvage((folder / "capas.json").read_text(encoding="utf-8", errors="replace"), folder)
        if data["covers"]:
            _save(folder, data)
        return data


def select_cover(folder: Path, number: int) -> None:
    with LOCK:
        data = load_covers(folder)
        if data["covers"]:
            _save(folder, {**data, "selected": number})


def restyle_cover(folder: Path, number: int, **changes) -> list[dict]:
    """Muda texto, fonte, cor ou lado de uma capa já feita. Sem IA, na hora."""
    with LOCK:
        return _restyle(folder, number, **changes)


def _restyle(folder: Path, number: int, move: int = 0, **changes) -> list[dict]:
    """`move`: -1 ou 1, anda o recorte da foto um quarto dele para a esquerda ou a direita."""
    data = load_covers(folder)
    cover = data["covers"][number - 1]
    cover.update({k: v for k, v in changes.items() if v is not None})
    if move:
        low, high = focus_range(Path(cover["frame"]), data["aspect"])
        now = max(low, min(high, float(_style(cover)["focus"])))  # o foco da IA pode estar além do que o recorte alcança
        cover["focus"] = round(max(low, min(high, now + (1 if move > 0 else -1) * (low * 2) / 4)), 3)
    style = _style(cover)
    cover.update(style)
    info: dict = {}  # a cor escolhida na tela vale; guarda a que saiu de fato
    render_cover(Path(cover["frame"]), cover["text"], Path(cover["path"]), data["aspect"], game=data.get("jogo", ""),
                 info=info, **series_extras(data.get("serie")), **style)
    cover.pop("shown", None)
    cover.update(info)
    _save(folder, data)
    return data["covers"]


def retext_cover(folder: Path, number: int, text: str) -> list[dict]:
    return restyle_cover(folder, number, text=text)


# ---------------- Cenas candidatas: o PC acha as mais fortes, você (ou a IA) escolhe ----------------

def _frame_scores(path: Path) -> tuple[float, float, float, float, "np.ndarray"]:
    import numpy as np
    rgb = np.asarray(Image.open(path).convert("RGB"), dtype=float)
    gray = rgb.mean(axis=2)
    laplace = 4 * gray[1:-1, 1:-1] - gray[:-2, 1:-1] - gray[2:, 1:-1] - gray[1:-1, :-2] - gray[1:-1, 2:]
    rg, yb = rgb[..., 0] - rgb[..., 1], 0.5 * (rgb[..., 0] + rgb[..., 1]) - rgb[..., 2]
    colorful = np.hypot(rg.std(), yb.std()) + 0.3 * np.hypot(rg.mean(), yb.mean())
    small = np.asarray(Image.open(path).convert("L").resize((16, 9)), dtype=float)
    return laplace.var(), colorful, gray.std(), gray.mean(), small


SHORT_SCAN = 90.0  # até aqui (Short) olha os trechos inteiros; vídeo maior passa pelo olhar rápido de picos


def _snapshot(ffmpeg: str, video: str | Path, seconds: float, path: Path) -> Path | None:
    """Uma foto pequena num segundo: pula direto para ele, sem decodificar o vídeo até ali."""
    subprocess.run([ffmpeg, "-v", "error", "-y", "-ss", f"{seconds:.2f}", "-i", str(video), "-frames:v", "1",
                    "-vf", "scale=320:-2", "-q:v", "4", str(path)], check=False)
    return path if path.exists() else None


def quick_frames(video: str | Path, items: list[dict], folder: Path, limit: int = 160, snap=None) -> list[tuple[float, Path, int]]:
    """Vídeo longo: uma foto pequena a cada poucos segundos, espalhada por todos os trechos, pulando direto no segundo
    (sem decodificar os minutos todos). Até `limit` fotos, seja o vídeo de 5 ou de 20 min."""
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    snap = snap or (lambda seconds, path: _snapshot(ffmpeg, video, seconds, path))
    total = sum(max(0.0, i["end"] - i["start"]) for i in items)
    every = max(2.0, total / limit)
    frames: list[tuple[float, Path, int]] = []
    for number, item in enumerate(items):
        seconds = item["start"] + min(1.0, (item["end"] - item["start"]) / 2)
        while seconds < item["end"]:
            path = snap(seconds, folder / f"cena-{number:02d}-{len(frames):03d}.jpg")
            if path:
                frames.append((seconds, path, number))
            seconds += every
    return frames


def scene_candidates(video: str | Path, items: list[dict], folder: Path, count: int = 24) -> list[dict]:
    """As cenas mais chamativas dos trechos do vídeo: nítidas, coloridas, com contraste e sem repetir.
    Short: olha os trechos inteiros. Vídeo longo: fotos rápidas espalhadas pelo vídeo todo (`quick_frames`), sem
    decodificar os minutos todos. Tudo medido no seu PC, sem IA. (Testado em 20/12 no longo de DMC5: procurar só em
    volta dos instantes mais agitados trazia clarão e personagem pequeno; a capa boa é o personagem grande, muitas
    vezes num instante calmo.)"""
    import numpy as np
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("cena-*.jpg"):
        old.unlink()
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    frames: list[tuple[float, Path, int]] = []
    if sum(max(0.0, i["end"] - i["start"]) for i in items) > SHORT_SCAN:
        frames = quick_frames(video, items, folder)
    else:
        for number, item in enumerate(items):
            duration = max(1.0, item["end"] - item["start"])
            step = max(0.5, duration / 40)  # até 40 fotos por trecho
            subprocess.run([ffmpeg, "-v", "error", "-y", "-ss", f"{item['start']:.2f}", "-t", f"{duration:.2f}",
                            "-i", str(video), "-vf", f"fps=1/{step:.3f}:round=up,scale=320:-2", "-q:v", "4",
                            str(folder / f"cena-{number:02d}-%03d.jpg")], check=True)
            for index, path in enumerate(sorted(folder.glob(f"cena-{number:02d}-*.jpg"))):
                frames.append((item["start"] + index * step, path, number))
    if not frames:
        return []

    data = [_frame_scores(path) for _, path, _ in frames]
    rank = lambda values: np.argsort(np.argsort(values)) / max(1, len(values) - 1)
    sharp, color, contrast = (rank(np.array([d[i] for d in data])) for i in range(3))
    scores = []
    for i, d in enumerate(data):
        brightness = d[3]
        # Escuro ou estourado demais. Capa escura some no feed (20/12: cena de 60 de brilho virou capa sem assunto).
        penalty = max(0.0, 75 - brightness) / 20 + max(0.0, brightness - 215) / 25
        # Só tira o que é ruim (borrado, escuro, estourado). Qual cena é boa, quem julga é a IA ou você: premiar
        # detalhe e contraste trazia explosão e chão cheio de coisa em vez do personagem.
        scores.append(0.6 * min(sharp[i], 0.6) + 0.2 * color[i] - penalty)

    # Reveza entre os trechos (a melhor de cada um, depois a 2ª melhor...), para não vir tudo da mesma luta.
    queues = [[int(i) for i in np.argsort(scores)[::-1] if frames[i][2] == number] for number in range(len(items))]
    chosen: list[int] = []
    while len(chosen) < count and any(queues):
        for queue in queues:
            while queue:
                i = queue.pop(0)
                time, thumb = frames[i][0], data[i][4]
                # Sem repetir: longe no tempo e visualmente diferente das já escolhidas.
                if not any(abs(time - frames[j][0]) < 0.9 or np.abs(thumb - data[j][4]).mean() < 8 for j in chosen):
                    chosen.append(i)
                    break
            if len(chosen) == count:
                break
    scenes = [{"time": frames[i][0], "path": str(frames[i][1])} for i in sorted(chosen, key=lambda j: frames[j][0])]
    (folder / "cenas.json").write_text(json.dumps(scenes, ensure_ascii=False, indent=1), encoding="utf-8")
    return scenes


def use_scene(folder: Path, number: int, video: str | Path, seconds: float) -> list[dict]:
    """Troca a foto de uma capa por outra cena, mantendo o texto. Sem IA."""
    with LOCK:
        data = load_covers(folder)
        cover = data["covers"][number - 1]
        grab_frame(video, seconds, Path(cover["frame"]))
        cover["time"] = seconds
        _save(folder, data)
        return restyle_cover(folder, number)
