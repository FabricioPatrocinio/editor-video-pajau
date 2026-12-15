"""A IA diz, olhando UMA foto de luta, onde fica a barra de vida do jogador. Uma vez por live."""
from __future__ import annotations

from pathlib import Path

from . import usage as usage_ledger
from .config import load_ai_settings
from .providers import ImagePart, TextPart, get_provider

HUD_PROMPT = """\
Você recebe uma foto de gameplay. Encontre a barra de vida (HP) do PERSONAGEM DO JOGADOR: a barra fixa da
interface, normalmente num canto (não as barras que aparecem sobre os inimigos nem a do boss no topo).
Se houver duas barras juntas, uma é a vida e a outra é vigor, energia ou especial: a vida costuma ser a de cima e a mais grossa.
Quero só a da vida, sem pegar a vizinha.
Responda a caixa só da parte que enche e esvazia (sem ícones nem números), em frações da foto de 0 a 1:
x e y do canto superior esquerdo, w e h de largura e altura. Se não houver barra de vida do jogador, existe=false.
"""

HUD_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "existe": {"type": "boolean"},
        "x": {"type": "number"}, "y": {"type": "number"}, "w": {"type": "number"}, "h": {"type": "number"},
    },
    "required": ["existe", "x", "y", "w", "h"],
    "additionalProperties": False,
}

HUD_JSON = 'Responda só com JSON: {"existe": true, "x": 0.1, "y": 0.9, "w": 0.15, "h": 0.02}'


def locate_bar(frame: Path) -> tuple[dict | None, str]:
    settings = load_ai_settings()
    usage_ledger.ensure_budget(settings.daily_limit_usd)
    result, usage = get_provider(settings).generate_plan(
        HUD_PROMPT, [TextPart("Foto de gameplay:"), ImagePart(frame)], HUD_SCHEMA, HUD_JSON)
    usage_ledger.record(usage)
    if not result.get("existe"):
        return None, usage.text
    box = {k: max(0.0, min(1.0, float(result.get(k, 0)))) for k in ("x", "y", "w", "h")}
    return (box if box["w"] > 0.02 and box["h"] > 0.002 else None), usage.text


BOSS_PROMPT = """\
Você recebe uma foto de gameplay. Encontre a barra de vida do BOSS: a barra grande e fixa da interface, normalmente no
alto ou embaixo, no centro, com o nome do boss perto. Não é a barra do jogador (num canto) nem as pequenas sobre inimigos.
Se houver duas barras juntas (vida e postura ou escudo), quero só a da vida, a que diminui com os golpes e não volta.
Responda a caixa da barra inteira (cheia ou não, sem o nome nem ícones), em frações da foto de 0 a 1:
x e y do canto superior esquerdo, w e h de largura e altura. Se não houver barra de boss na foto, existe=false.
"""


def locate_boss_bar(frame: Path) -> tuple[dict | None, str]:
    """Onde fica a barra de vida do boss (#48). Uma vez por live, como a do jogador."""
    settings = load_ai_settings()
    usage_ledger.ensure_budget(settings.daily_limit_usd)
    result, usage = get_provider(settings).generate_plan(
        BOSS_PROMPT, [TextPart("Foto de gameplay:"), ImagePart(frame)], HUD_SCHEMA, HUD_JSON)
    usage_ledger.record(usage)
    if not result.get("existe"):
        return None, usage.text
    box = {k: max(0.0, min(1.0, float(result.get(k, 0)))) for k in ("x", "y", "w", "h")}
    return (box if box["w"] > 0.05 and box["h"] > 0.002 else None), usage.text
