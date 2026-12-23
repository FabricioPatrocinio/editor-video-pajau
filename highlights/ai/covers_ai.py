"""A IA escolhe as 3 capas olhando UMA imagem com as cenas mais fortes, numeradas.

Roda sozinha ao gerar o vídeo. Chamada pequena: uns 2 mil tokens pela API.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from .. import language
from ..export.cover_styles import prompt as style_prompt
from ..export.covers import COLORS, FONTS, _font
from ..honesty import claims
from . import usage as usage_ledger
from .config import load_ai_settings
from .providers import ImagePart, TextPart, get_provider

COVER_PROMPT = f"""\
Você é designer de capas (thumbnails) de vídeos de jogos no YouTube, das que fazem as pessoas clicarem.
A imagem tem cenas numeradas de um vídeo. Monte as 3 melhores capas:
- Cena: UM assunto que se reconhece num segundo, mesmo do tamanho de um selo: o personagem ou o boss inteiro (ou da
  cintura para cima), em pose forte, separado do fundo. Fundo simples ganha de fundo cheio. Rosto, armadura, arma
  erguida, boss de frente encarando funcionam muito. Prefira o instante logo antes ou depois do golpe, quando dá para
  ver quem é quem.
- Recuse: close em que não se entende o que é, explosão ou clarão cobrindo o assunto, borrão de movimento, personagem
  pequeno e longe, tela azul ou preto e branco de efeito, menu. Cada capa com uma cena e um assunto diferentes
  (por exemplo: uma do herói, uma do boss, uma dos dois frente a frente).
- Feitos ("sem tomar dano", "de primeira", "sem morrer") só se estiverem em "Feitos comprovados"; fora da lista, nunca.
- "text": 2 a 4 palavras em português do Brasil, que despertem curiosidade ou emoção sem mentir
  e sem repetir o título. Capa boa tem pouco texto.
- "destaque": a palavra (ou duas seguidas) que carrega o peso da mensagem, copiada do "text": o número, o nome do boss, o
  verbo forte. Só ela ganha a cor; o resto fica branco.
- "side": onde vai o texto, "esquerda", "direita" ou "baixo", sempre do lado oposto ao assunto,
  para não cobrir o rosto ou o boss.
- "focus": onde está o assunto na largura da cena, de 0 (esquerda) a 1 (direita).
- "color": a cor do destaque, pelo sentimento da mensagem: vermelho = perigo, raiva, derrota; amarelo = vitória, conquista;
  laranja = ação, fúria; ciano = calma, mistério, frio; verde = sorte, recompensa; rosa = humor, absurdo.
  Se a cena já é dessa cor onde vai o texto, use a próxima que combine. As 3 capas não precisam ter a mesma cor.
- "font": {", ".join(FONTS)} (anton = impacto/sério, luckiest = divertida, bangers = quadrinho/ação).
- "why": uma frase curta dizendo por que essa capa chama o clique.
"""

COVER_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "covers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "number": {"type": "integer"},
                    "text": {"type": "string"},
                    "destaque": {"type": "string"},
                    "side": {"type": "string", "enum": ["esquerda", "direita", "baixo"]},
                    "focus": {"type": "number"},
                    "color": {"type": "string", "enum": list(COLORS)},
                    "font": {"type": "string", "enum": list(FONTS)},
                    "why": {"type": "string"},
                },
                "required": ["number", "text", "destaque", "side", "focus", "color", "font", "why"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["covers"],
    "additionalProperties": False,
}

COVER_JSON = ('Responda só com JSON: {"covers": [{"number": 1, "text": "...", "destaque": "...", "side": "direita", "focus": 0.3, '
              '"color": "amarelo", "font": "anton", "why": "..."}]}')


VERTICAL = """
ATENÇÃO, a capa é VERTICAL (9:16): a cena entra numa faixa quase horizontal com METADE da largura da foto, centrada em
"focus", sem a interface do alto e de baixo; o texto fica acima da faixa, nunca em cima da cena. Escolha cena com o
jogador e o inimigo inteiros e grandes nessa metade (de perto, frente a frente, no golpe), e ponha "focus" no centro deles.
Evite tela tomada por uma cor só ou personagem pequeno em cena escura.
"""


def mark(text: str, highlight: str) -> str:
    """"Benkei caiu de vez" + "caiu" = "Benkei *caiu* de vez". Destaque que não está no texto é ignorado."""
    words, wanted = text.split(), highlight.lower().split()
    for start in range(len(words) - len(wanted) + 1) if wanted else []:
        if [w.lower().strip(".,!?") for w in words[start:start + len(wanted)]] == [w.strip(".,!?") for w in wanted]:
            words[start] = "*" + words[start]
            words[start + len(wanted) - 1] += "*"
            return " ".join(words)
    return text


def scenes_sheet(scenes: list[dict], output: Path) -> Path:
    """Folha única com as cenas numeradas (4 por linha), para a IA ver tudo numa imagem só."""
    columns, width, height = 4, 392, 220
    rows = (len(scenes) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * width, rows * height), (0, 0, 0))
    draw = ImageDraw.Draw(sheet)
    font = _font(44)
    for number, scene in enumerate(scenes, 1):
        x, y = (number - 1) % columns * width, (number - 1) // columns * height
        sheet.paste(ImageOps.fit(Image.open(scene["path"]).convert("RGB"), (width, height)), (x, y))
        draw.text((x + 10, y + 6), str(number), font=font, fill=(255, 214, 0), stroke_width=4, stroke_fill=(0, 0, 0))
    output.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(output, "JPEG", quality=80)
    return output


def pick_covers(scenes: list[dict], folder: Path, context: str, aspect: str = "16:9",
                proven: list[str] | None = None, choice: str = "pt", game: str = "",
                avoid: list[str] | None = None) -> tuple[list[dict], str]:
    """`choice`: o idioma da publicação (language.py). `avoid`: cores das últimas capas do jogo, proibidas no destaque
    (make_covers confere de novo). Devolve as ideias de capa (com o segundo da cena) e o texto de uso de tokens."""
    settings = load_ai_settings()
    usage_ledger.ensure_budget(settings.daily_limit_usd)
    sheet = scenes_sheet(scenes, folder / "folha.jpg")
    parts = [TextPart(f"Sobre o vídeo: {context or 'gameplay'}\nFeitos comprovados: {', '.join(proven or []) or 'nenhum'}\nCenas numeradas de 1 a {len(scenes)}:"),
             ImagePart(sheet)]
    result, usage = get_provider(settings).generate_plan(
        language.prompt(COVER_PROMPT + style_prompt(game) + (VERTICAL if aspect == "9:16" else "") + (
            f"\nAs últimas capas deste jogo usaram {' e '.join(avoid)} no destaque: NÃO use essas cores agora, para a "
            f"grade do canal não ficar toda igual.\n" if avoid else ""), choice), parts,
        COVER_SCHEMA, COVER_JSON)
    usage_ledger.record(usage)
    ideas, used = [], set()
    for raw in result.get("covers", []):
        try:
            number = int(raw["number"])
            scene = scenes[number - 1]
        except (KeyError, ValueError, IndexError, TypeError):
            continue
        if number in used or claims(str(raw.get("text", "")), set(proven or [])):
            continue
        used.add(number)
        ideas.append({**{k: raw.get(k) for k in ("text", "side", "focus", "color", "font", "why")},
                      "text": mark(str(raw.get("text", "")), str(raw.get("destaque", ""))),
                      "time": scene["time"], "seen": True})
        if len(ideas) == 3:
            break
    return ideas, usage.text
