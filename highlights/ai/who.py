"""Quem é quem: o personagem do jogador, a barra dele e os inimigos, para nenhuma IA trocar um pelo outro.

Uma pergunta pequena por gravação (16 fotos numa folha só), guardada na pasta da live (quem.json). O que a pessoa
confirmou ou corrigiu fica em data/personagens.json, por jogo e personagem: só pergunta de novo se aparecer outro."""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from ..analysis.frames import grab_frame
from ..log import problem
from . import usage as usage_ledger
from .config import env_flag, load_ai_settings
from .providers import ImagePart, TextPart, get_provider

MEMORY = Path("data") / "personagens.json"
FIELDS = ("personagem", "aparencia", "vida", "inimigos", "finalizacao", "nota")
PHOTOS, COLS, SIZE = 16, 4, (480, 270)

WHO_PROMPT = """\
Você recebe 16 fotos numeradas de uma gravação de jogo, espalhadas do começo ao fim. Diga quem é quem, para outra IA que
vai procurar as melhores lutas não confundir o personagem do jogador com os inimigos. Cada resposta tem até 25 palavras, é
visual e não cita número de foto. Não chute: nome de jogo, personagem ou aliado só entra se estiver ESCRITO numa foto, se o
criador disse, ou se você tem certeza. Um nome errado atrapalha mais do que nenhum.
O personagem do jogador é o que a câmera segue e que aparece em quase todas as fotos; os inimigos mudam.
- "jogo": o nome do jogo que o criador disse. Se ele não disse e o nome não está escrito numa foto, "".
- "tem_luta": true se é um jogo em que o jogador derrota inimigos.
- "personagem": o nome do protagonista, que o nome do jogo ajuda a saber, ou o que ele é ("samurai", "soldado") se não souber o nome.
- "aparencia": como reconhecer ele numa foto pequena (roupa, cor, cabelo, arma).
- "vida": onde fica a barra de vida DELE na tela e como ela é. "" se não aparece.
- "inimigos": como reconhecer os inimigos comuns e onde aparece a vida deles e a do boss. Só o que as fotos mostram.
- "finalizacao": como se vê que um inimigo morreu ou foi finalizado (cai, some, solta almas, câmera de perto...).
  Se as fotos não mostram, "".
- "nota": se o jogo mostra na tela que o jogador está indo bem (letra de estilo, contador de combo, "perfect"), onde
  aparece e qual é o valor máximo. "" se as fotos não mostram nada disso.
- "foto": o número da foto em que o personagem do jogador aparece melhor, de preferência com um inimigo junto.
Se vierem personagens já conhecidos e um deles é o desta gravação, repita o "personagem" com o mesmo nome.
"""
_TEXTS = ("jogo", *FIELDS)
WHO_SCHEMA: dict = {
    "type": "object",
    "properties": {**{k: {"type": "string"} for k in _TEXTS}, "tem_luta": {"type": "boolean"}, "foto": {"type": "integer"}},
    "required": [*_TEXTS, "tem_luta", "foto"], "additionalProperties": False,
}
WHO_JSON = ('Responda só com JSON: {"jogo": "...", "tem_luta": true, "personagem": "...", "aparencia": "...", "vida": "...", '
            '"inimigos": "...", "finalizacao": "...", "nota": "", "foto": 3}')


def _key(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", plain)


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def known(game: str) -> list[dict]:
    """Os personagens que a pessoa já confirmou neste jogo."""
    return [s for s in _read(MEMORY).get(_key(game), []) if isinstance(s, dict)] if _key(game) else []


def confirm(live: Path, sheet: dict) -> dict:
    """A pessoa olhou (e talvez corrigiu): vale para esta gravação e para as próximas do mesmo jogo."""
    sheet = {**sheet, "confirmado": True}
    live.mkdir(parents=True, exist_ok=True)
    (live / "quem.json").write_text(json.dumps(sheet, ensure_ascii=False, indent=1), encoding="utf-8")
    if _key(sheet.get("jogo", "")):
        data = _read(MEMORY)
        others = [s for s in known(sheet["jogo"]) if _key(s.get("personagem", "")) != _key(sheet["personagem"])]
        data[_key(sheet["jogo"])] = [{k: sheet.get(k, "") for k in _TEXTS}, *others]
        MEMORY.parent.mkdir(parents=True, exist_ok=True)
        MEMORY.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return sheet


def _ask(photos: list[Path], folder: Path, game: str) -> dict:
    from PIL import Image, ImageDraw
    settings = load_ai_settings()
    usage_ledger.ensure_budget(settings.daily_limit_usd)
    rows = (len(photos) + COLS - 1) // COLS
    board = Image.new("RGB", (COLS * SIZE[0], rows * (SIZE[1] + 18)), "black")
    draw = ImageDraw.Draw(board)
    for i, photo in enumerate(photos):
        x, y = i % COLS * SIZE[0], i // COLS * (SIZE[1] + 18)
        draw.text((x + 4, y + 3), f"FOTO {i + 1}", fill="yellow")
        board.paste(Image.open(photo).convert("RGB").resize(SIZE), (x, y + 18))
    board.save(folder / "folha.jpg", quality=85)
    context = {"jogo": game or "o criador não disse", "personagens_ja_conhecidos": [
        {k: s.get(k, "") for k in ("personagem", "aparencia")} for s in known(game)]}
    result, usage = get_provider(settings).generate_plan(
        WHO_PROMPT, [TextPart(json.dumps(context, ensure_ascii=False)), ImagePart(folder / "folha.jpg")], WHO_SCHEMA, WHO_JSON)
    usage_ledger.record(usage)
    return {**{k: str(result.get(k) or "").strip()[:400] for k in _TEXTS}, "tem_luta": bool(result.get("tem_luta", True)),
            "foto": int(result.get("foto") or 1), "uso": usage.text}


def identify(video: str | Path, live: Path, duration: float, game: str = "") -> dict:
    """A ficha de quem é quem desta gravação ({} se não deu: tudo segue como antes). "confirmado": a pessoa já conferiu."""
    if not env_flag("PAJAU_QUEM", True):
        return {}
    saved = _read(live / "quem.json")
    if saved and (saved.get("confirmado") or not game.strip() or _key(game) == _key(saved.get("jogo", ""))):
        return saved
    try:
        folder = live / "quem"
        folder.mkdir(parents=True, exist_ok=True)
        photos = [grab_frame(video, duration * (i + 0.5) / PHOTOS, folder / f"{i + 1}.jpg", SIZE[0]) for i in range(PHOTOS)]
        sheet = _ask(photos, folder, game)
        sheet["jogo"] = game.strip() or sheet["jogo"]
        sheet["foto"] = min(max(1, sheet["foto"]), len(photos))
        old = next((s for s in known(sheet["jogo"]) if _key(s.get("personagem", "")) == _key(sheet["personagem"])), None)
        if old:
            sheet = {**sheet, **{k: old.get(k, "") for k in FIELDS}, "confirmado": True}
        (live / "quem.json").write_text(json.dumps(sheet, ensure_ascii=False, indent=1), encoding="utf-8")
        return sheet
    except Exception as error:
        problem("quem é quem", error, pasta=live.name)
        return {}


def load(live: Path) -> dict:
    return _read(live / "quem.json")


def prompt_text(sheet: dict) -> str:
    """A ficha em texto, para acompanhar o pedido em todas as IAs que olham fotos."""
    if not sheet.get("personagem"):
        return ""
    lines = [f"QUEM É QUEM{' (conferido pelo criador)' if sheet.get('confirmado') else ''}: o jogador controla "
             f"{sheet['personagem']} ({sheet.get('aparencia') or 'o que a câmera segue'}). Todos os outros que lutam com ele são "
             "inimigos: não troque um pelo outro."]
    for key, label in (("vida", "Barra de vida do jogador"), ("inimigos", "Inimigos"), ("finalizacao", "Inimigo derrotado"),
                       ("nota", "Nota que o jogo dá na tela")):
        if sheet.get(key):
            lines.append(f"{label}: {sheet[key]}")
    return "\n".join(lines)
