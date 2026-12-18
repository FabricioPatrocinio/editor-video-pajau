"""Modo tutorial: depois que as cenas estão escolhidas, a IA olha as fotos delas (uma a cada meio segundo, com o segundo
da gravação) e escreve os passos que ensinam a mecânica: o que mostrar, quando, e onde parar a imagem.

Uma chamada só, e só no modo tutorial. O PC desenha o texto e congela a imagem (export/tutorial.py)."""
from __future__ import annotations

from pathlib import Path

from .. import language
from ..analysis.frames import sample_frames
from ..export.sheets import build_timeline_sheets
from . import usage as usage_ledger
from .config import load_ai_settings
from .providers import ImagePart, Part, TextPart, get_provider

MAX_PHOTOS = 160

PROMPT = """\
Você é quem ensina uma mecânica de jogo num vídeo curto de dica. As cenas já foram escolhidas e estão em ordem. Você
recebe as fotos de cada cena com o segundo da gravação em cada foto. Escreva os PASSOS que ensinam a mecânica pedida.

- Cada passo: "cena" (número), "em" (o segundo da gravação em que o texto aparece, copiado de uma foto), "texto" e "efeito".
- "texto": curto, até 7 palavras, em português do Brasil, falando com quem assiste ("Espere o brilho da espada",
  "Cedo demais: ele defende", "Agora: aperte o ataque!"). Sem emoji. Diga o que se VÊ nas fotos, nunca invente botão,
  nome de golpe ou número que não esteja na tela ou no pedido.
- "efeito": "congelar" no instante exato que a pessoa precisa ver (o sinal, o brilho, o momento de apertar): a imagem para
  ali com o texto em cima. "lenta" no golpe que vale ver devagar. "" no resto. No máximo 2 "congelar" no vídeo todo e
  1 "lenta" por cena.
- Se uma cena mostra o erro (cedo demais, tarde demais, apanhou), diga que é o erro; na cena do acerto, diga o que mudou.
- De 2 a 4 passos por cena que ensina; cena que não ensina nada fica sem passo. Passos da mesma cena com 1 s ou mais
  entre eles.
- "titulos": 3 títulos no formato de dica, curtos, com o nome do jogo se souber ("Como fazer o Issen em Onimusha",
  "O timing do Issen que ninguém te conta"). Sem prometer o que as cenas não mostram.
"""

SCHEMA: dict = {
    "type": "object",
    "properties": {
        "passos": {"type": "array", "items": {
            "type": "object",
            "properties": {"cena": {"type": "integer"}, "em": {"type": "number"}, "texto": {"type": "string"},
                           "efeito": {"type": "string", "enum": ["", "congelar", "lenta"]}},
            "required": ["cena", "em", "texto", "efeito"], "additionalProperties": False}},
        "titulos": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["passos", "titulos"],
    "additionalProperties": False,
}
JSON_HINT = ('Responda só com JSON: {"passos": [{"cena": 1, "em": 12.5, "texto": "Espere o brilho da espada", '
             '"efeito": "congelar"}], "titulos": ["Como fazer o Issen em Onimusha"]}')


def teach(video: str | Path, items: list[dict], mechanic: str, request: str,
          folder: Path, choice: str = "pt") -> tuple[list[dict], list[str], str]:
    """Os itens com "steps" preenchidos (e a câmera lenta onde a IA pediu), os títulos de dica e o uso de tokens."""
    settings = load_ai_settings()
    usage_ledger.ensure_budget(settings.daily_limit_usd)
    total = sum(i["end"] - i["start"] for i in items)
    step = max(0.5, round(total / MAX_PHOTOS, 1))
    photos = []
    for number, item in enumerate(items, 1):
        photos += [(t, path, f"CENA {number}") for t, path in
                   sample_frames(video, folder / f"{number}", step, item["start"], item["end"] - item["start"])]
    parts: list[Part] = []
    for text, sheet in build_timeline_sheets(photos, folder / "folhas", title="tutorial", ordered=False):
        parts += [TextPart(text), ImagePart(sheet)]
    scenes = "\n".join(f"CENA {n}: {i['start']:.1f} a {i['end']:.1f} s" for n, i in enumerate(items, 1))
    parts.append(TextPart(f"Cenas:\n{scenes}\n\nMecânica a ensinar: {mechanic or 'a do pedido'}\nPedido do criador: {request}"))
    result, usage = get_provider(settings).generate_plan(language.prompt(PROMPT, choice), parts, SCHEMA, JSON_HINT)
    usage_ledger.record(usage)
    items = [{**item, "steps": []} for item in items]
    for raw in result.get("passos", []):
        try:
            item = items[int(raw["cena"]) - 1]
            at = float(raw["em"])
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if not item["start"] <= at <= item["end"]:
            continue
        effect = str(raw.get("efeito") or "")
        if effect == "lenta":  # a câmera lenta é o efeito do trecho (um por trecho), no segundo do passo
            item.update(impact=round(at, 2), effect="lenta")
            effect = ""
        item["steps"].append({"em": round(at, 2), "texto": str(raw.get("texto", ""))[:60], "efeito": effect})
    titles = [str(t).strip()[:100] for t in result.get("titulos", []) if str(t).strip()][:3]
    return items, titles, usage.text
