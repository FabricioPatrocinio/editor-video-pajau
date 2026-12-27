"""Câmera inteligente do Short: a IA aponta, em fotos pequenas de cada trecho, onde está o jogador e com quem ele luta.
O PC faz o resto (export/framing.py). Uma chamada por Short, guardada em enquadramento.json: gerar de novo não gasta."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from . import usage as usage_ledger
from .config import load_ai_settings
from .providers import ImagePart, TextPart, get_provider

EVERY = 1.5      # uma foto a cada 1,5 s
MOST = 16        # no máximo 16 fotos por trecho (uma folha)
CELL = (480, 270)
FILE = "enquadramento.json"

PROMPT = """\
Você recebe folhas de fotos de trechos de um vídeo de jogo, uma folha por trecho. Cada foto tem o tempo (t=, em segundos
desde o início do trecho) e uma grade de 10 x 10 (as linhas amarelas marcam o meio).
Em cada foto, marque com uma caixa:
- "jogador": o personagem controlado pelo jogador (o herói, normalmente perto do centro e de costas ou de lado).
- "alvo": o inimigo ou boss com quem ele está lutando naquele momento (o mais perto ou o que ele ataca). Se houver vários,
  só o principal.
Em vídeo que não é de luta, "alvo" é o que mais chama atenção junto do jogador.
- "pose": true só quando vale a pena ver o personagem de perto: o jogador provocando, fazendo pose, parado encarando o
  inimigo, guardando a espada depois do golpe final, ou o boss se apresentando. Lutando, correndo ou desviando: false.
Caixas em frações da foto (0 a 1): x e y do canto superior esquerdo, w e h. Use a grade para acertar. Caixa justa no corpo,
sem a barra de vida nem o texto da tela. Se não aparecer (cutscene sem o jogador, menu, tela preta, borrão), w = 0.
Responda todas as fotos de todas as folhas.
"""

_BOX = {"type": "object", "properties": {k: {"type": "number"} for k in "xywh"}, "required": list("xywh"),
        "additionalProperties": False}
SCHEMA: dict = {
    "type": "object",
    "properties": {"trechos": {"type": "array", "items": {
        "type": "object",
        "properties": {"trecho": {"type": "integer"}, "fotos": {"type": "array", "items": {
            "type": "object", "properties": {"t": {"type": "number"}, "jogador": _BOX, "alvo": _BOX,
                                              "pose": {"type": "boolean"}},
            "required": ["t", "jogador", "alvo", "pose"], "additionalProperties": False}}},
        "required": ["trecho", "fotos"], "additionalProperties": False}}},
    "required": ["trechos"],
    "additionalProperties": False,
}
JSON_HINT = ('Responda só com JSON: {"trechos": [{"trecho": 1, "fotos": [{"t": 0.3, "jogador": {"x": 0.45, "y": 0.4, '
             '"w": 0.08, "h": 0.3}, "alvo": {"x": 0.55, "y": 0.3, "w": 0.2, "h": 0.4}, "pose": false}]}]}')


def key(start: float, end: float) -> str:
    return f"{start:.2f}-{end:.2f}"


def times(duration: float) -> list[float]:
    """Os segundos das fotos, contados do início do trecho."""
    step = max(EVERY, duration / MOST)
    count = max(1, int((duration - 0.3) // step) + 1)
    return [round(0.3 + i * step, 2) for i in range(count) if 0.3 + i * step < duration]


def sheet(video: str | Path, start: float, end: float, path: Path) -> list[float]:
    """Folha com as fotos do trecho, cada uma com o tempo e a grade. Devolve os tempos."""
    from PIL import Image, ImageDraw
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    moments, cells = times(end - start), []
    for moment in moments:
        raw = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{start + moment:.2f}", "-i", str(video), "-frames:v", "1",
                              "-vf", f"scale={CELL[0]}:{CELL[1]}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True).stdout
        image = Image.frombytes("RGB", CELL, raw) if len(raw) == CELL[0] * CELL[1] * 3 else Image.new("RGB", CELL)
        draw = ImageDraw.Draw(image)
        for i in range(1, 10):
            color = (255, 230, 0) if i == 5 else (110, 110, 110)
            draw.line([(i * CELL[0] // 10, 0), (i * CELL[0] // 10, CELL[1])], fill=color)
            draw.line([(0, i * CELL[1] // 10), (CELL[0], i * CELL[1] // 10)], fill=color)
        draw.rectangle([0, 0, 64, 15], fill=(0, 0, 0))
        draw.text((4, 2), f"t={moment:.1f}", fill=(255, 255, 255))
        cells.append(image)
    columns = 4
    page = Image.new("RGB", (columns * (CELL[0] + 4), -(-len(cells) // columns) * (CELL[1] + 4)))
    for i, cell in enumerate(cells):
        page.paste(cell, ((i % columns) * (CELL[0] + 4), (i // columns) * (CELL[1] + 4)))
    path.parent.mkdir(parents=True, exist_ok=True)
    page.save(path, quality=85)
    return moments


def _box(raw) -> dict | None:
    try:
        box = {k: max(0.0, min(1.0, float(raw[k]))) for k in "xywh"}
    except (KeyError, TypeError, ValueError):
        return None
    return box if box["w"] > 0.01 and box["h"] > 0.01 else None


def mark(video: str | Path, cuts: list[tuple[float, float]], folder: Path) -> tuple[dict[str, list[dict]], str]:
    """{key(início, fim): [{"t", "jogador", "alvo"}]} de cada trecho, e o uso de tokens ("" se veio tudo do cache)."""
    saved_path = folder / FILE
    try:
        saved = json.loads(saved_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    missing = [(start, end) for start, end in cuts if key(start, end) not in saved]
    if not missing:
        return {key(s, e): saved[key(s, e)] for s, e in cuts}, ""
    settings = load_ai_settings()
    usage_ledger.ensure_budget(settings.daily_limit_usd)
    parts, moments = [], []
    for number, (start, end) in enumerate(missing, 1):
        image = folder / "enquadramento" / f"trecho-{number:02d}.jpg"
        moments.append(sheet(video, start, end, image))
        parts += [TextPart(f"Trecho {number} ({len(moments[-1])} fotos):"), ImagePart(image)]
    result, usage = get_provider(settings).generate_plan(PROMPT, parts, SCHEMA, JSON_HINT)
    usage_ledger.record(usage)
    for raw in result.get("trechos", []):
        try:
            number = int(raw["trecho"])
            start, end = missing[number - 1]
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        marks = []
        for photo in raw.get("fotos") or []:
            try:
                moment = float(photo["t"])
            except (KeyError, TypeError, ValueError):
                continue
            if 0 <= moment <= end - start:
                marks.append({"t": moment, "jogador": _box(photo.get("jogador")), "alvo": _box(photo.get("alvo")),
                              **({"pose": True} if photo.get("pose") is True else {})})
        saved[key(start, end)] = marks
    saved_path.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
    return {key(s, e): saved.get(key(s, e), []) for s, e in cuts}, usage.text
