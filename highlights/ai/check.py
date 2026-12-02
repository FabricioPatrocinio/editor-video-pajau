"""O fiscal: depois do plano, a IA olha só os trechos escolhidos, com 4 fotos por segundo, procurando o que o
pedido proíbe. Pega o que a barra de vida não mostra (ex.: ser arremessado num modo em que não se perde vida)."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from . import usage as usage_ledger
from .config import load_ai_settings
from .providers import ImagePart, Part, TextPart, get_provider

FPS = 4
COLUMNS, ROWS = 4, 6
MAX_SECONDS = 150  # acima disso (vídeo longo) as fotos custariam caro demais

CHECK_PROMPT = """\
Você é o fiscal de um vídeo de jogo. Os trechos já foram escolhidos; sua única tarefa é achar, dentro deles, o que o
criador mandou IGNORAR. Você recebe fotos em sequência, 4 por segundo, da esquerda para a direita e de cima para baixo,
cada uma com o segundo exato escrito no alto (ex.: 1205.25). Compare cada foto com a anterior para entender o movimento.

Golpe sofrido = o personagem do JOGADOR é atingido: é arremessado, cai, rola no chão sem controle, cambaleia, é agarrado
ou tem o corpo jogado para trás, mesmo que a barra de vida não mude e mesmo transformado ou com poder ativo.
NÃO é golpe sofrido: defender ou aparar (espadas se chocando, faíscas, ele continua de pé e firme), esquivar ou rolar de
propósito, atacar, pular, carregar poder, travar espadas. Quem apanha ser o INIMIGO também não conta.

Marque também, sempre, como "outro": menu, inventário, mapa, pausa ou roda de armas/itens aberta sobre o jogo.

Responda só o que dá para ver com clareza. Para cada ocorrência: "de" e "ate" em segundos (do instante do impacto até o
personagem se recompor), "tipo" ("golpe sofrido", "morte" ou "outro") e "o_que" em poucas palavras. Ignore regras sobre
fala ou som: elas não aparecem em fotos. Se não houver nada, devolva a lista vazia.
"""

CHECK_SCHEMA: dict = {
    "type": "object",
    "properties": {"achados": {"type": "array", "items": {
        "type": "object",
        "properties": {"de": {"type": "number"}, "ate": {"type": "number"},
                       "tipo": {"type": "string", "enum": ["golpe sofrido", "morte", "outro"]},
                       "o_que": {"type": "string"}},
        "required": ["de", "ate", "tipo", "o_que"], "additionalProperties": False}}},
    "required": ["achados"], "additionalProperties": False,
}
CHECK_JSON = 'Responda só com JSON: {"achados": [{"de": 10.0, "ate": 11.5, "tipo": "golpe sofrido", "o_que": "..."}]}'


def dense_sheets(video: str | Path, start: float, end: float, folder: Path) -> list[tuple[str, Path]]:
    """Folhas com 24 fotos (6 s cada), com o segundo da live escrito em cada foto."""
    from PIL import Image, ImageDraw

    from ..export.covers import _font
    folder.mkdir(parents=True, exist_ok=True)
    width, height = 392, 220
    raw = subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-v", "error", "-ss", f"{start:.2f}", "-t",
                          f"{end - start:.2f}", "-i", str(video), "-an", "-vf",
                          f"fps={FPS}:round=up,scale={width}:{height}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    size, font, sheets = width * height * 3, _font(22), []
    photos = [raw[i:i + size] for i in range(0, len(raw) // size * size, size)]
    for first in range(0, len(photos), COLUMNS * ROWS):
        batch = photos[first:first + COLUMNS * ROWS]
        sheet = Image.new("RGB", (COLUMNS * width, (len(batch) + COLUMNS - 1) // COLUMNS * height))
        draw = ImageDraw.Draw(sheet)
        for index, photo in enumerate(batch):
            x, y = index % COLUMNS * width, index // COLUMNS * height
            sheet.paste(Image.frombytes("RGB", (width, height), photo), (x, y))
            draw.text((x + 150, y + 2), f"{start + (first + index) / FPS:.2f}", font=font, fill=(255, 230, 0),
                      stroke_width=3, stroke_fill=(0, 0, 0))
        low = start + first / FPS
        path = folder / f"{low:.2f}.jpg"
        sheet.save(path, "JPEG", quality=82)
        sheets.append((f"Fotos de {low:.2f} a {low + (len(batch) - 1) / FPS:.2f} s:", path))
    return sheets


def find_violations(video: str | Path, windows: list[tuple[float, float]], avoid: str, request: str,
                    folder: Path) -> tuple[list[dict], str]:
    """O que o pedido proíbe dentro dos trechos, com início e fim em segundos da live."""
    settings = load_ai_settings()
    usage_ledger.ensure_budget(settings.daily_limit_usd)
    parts: list[Part] = []
    for number, (start, end) in enumerate(windows, 1):
        parts.append(TextPart(f"TRECHO {number}: {start:.2f} a {end:.2f} s"))
        for text, sheet in dense_sheets(video, start, end, folder):
            parts += [TextPart(text), ImagePart(sheet)]
    parts.append(TextPart(f"O que o criador mandou ignorar: {avoid or '(nada no campo Ignorar)'}\nPedido completo: {request}"))
    result, usage = get_provider(settings).generate_plan(CHECK_PROMPT, parts, CHECK_SCHEMA, CHECK_JSON)
    usage_ledger.record(usage)
    found = []
    for raw in result.get("achados", []):
        try:
            low, high = float(raw["de"]), float(raw["ate"])
        except (KeyError, TypeError, ValueError):
            continue
        if high >= low and any(low < b and high > a for a, b in windows):
            found.append({"tipo": raw.get("tipo", "outro"), "de": low, "ate": high, "o_que": str(raw.get("o_que", ""))[:120]})
    return found, usage.text
