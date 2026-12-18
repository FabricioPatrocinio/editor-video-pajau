"""A tradução do título, da descrição e dos capítulos, para o YouTube mostrar a cada pessoa no idioma dela (#55).

Uma chamada pequena, só de texto (uns 2 mil tokens), e só em canal com dois idiomas."""
from __future__ import annotations

import json

from ..honesty import claims, trim
from ..language import NAMES
from . import usage as usage_ledger
from .config import load_ai_settings
from .providers import TextPart, get_provider

PROMPT = """\
Você traduz textos de vídeos de jogos no YouTube para {idioma}, como um criador que joga e fala {idioma} escreveria.
- Passe o sentido e a emoção, nunca palavra por palavra. Título tem que continuar chamando o clique, com até 90 caracteres.
- Nome de boss, golpe, lugar e jogo fica como no jogo ("Issen", "Rasho-gan", "Onimusha: Way of the Sword").
- Mantenha números, "1440p 60FPS", hashtags e quebras de linha como estão.
- Não acrescente nada: nenhum feito, número ou promessa que não esteja no original.
- Devolva os títulos e os capítulos na mesma ordem e na mesma quantidade.
"""
_LIST = {"type": "array", "items": {"type": "string"}}
SCHEMA: dict = {"type": "object", "properties": {"titles": _LIST, "description": {"type": "string"}, "chapters": _LIST},
                "required": ["titles", "description", "chapters"], "additionalProperties": False}
JSON_HINT = 'Responda só com JSON: {"titles": ["..."], "description": "...", "chapters": ["..."]}'


def translate(publication: dict, chapters: list[str], target: str) -> tuple[dict, str]:
    """({"idioma", "titles", "description", "capitulos": {original: tradução}}, uso). Os títulos ficam na ordem dos
    originais; "" onde a tradução não serviu."""
    settings = load_ai_settings()
    usage_ledger.ensure_budget(settings.daily_limit_usd)
    titles, names = publication.get("titles") or [], list(dict.fromkeys(c for c in chapters if c))
    source = {"titles": titles, "description": publication.get("description", ""), "chapters": names}
    result, usage = get_provider(settings).generate_plan(
        PROMPT.format(idioma=NAMES[target]), [TextPart(json.dumps(source, ensure_ascii=False, indent=1))], SCHEMA, JSON_HINT)
    usage_ledger.record(usage)
    proven = set(publication.get("feitos") or [])
    same = lambda key, source: [str(t).strip() for t in result.get(key) or []] if len(result.get(key) or []) == len(source) else []
    description = str(result.get("description") or "").strip()
    if claims(description, proven):  # a tradução inventou um feito: melhor sem ela
        description = ""
    return {"idioma": target, "titles": [trim(t, proven) for t in same("titles", titles)], "description": description,
            "capitulos": {a: b for a, b in zip(names, same("chapters", names)) if b and not claims(b, proven)}}, usage.text
