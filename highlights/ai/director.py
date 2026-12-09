"""O diretor: antes de o vídeo ficar pronto, a IA assiste à montagem inteira (uma foto por segundo) e dá nota a cada cena.

Quem escolheu as cenas viu a live de longe e pode errar. Aqui não se acredita na descrição: vale o que as fotos mostram.
Cena sem nada acontecendo sai, parte morta é cortada, e uma reserva boa entra no lugar (montage.polish)."""
from __future__ import annotations

from pathlib import Path

from ..analysis.frames import sample_frames
from ..export.sheets import build_timeline_sheets
from . import usage as usage_ledger
from .config import load_ai_settings
from .providers import ImagePart, Part, TextPart, get_provider

MAX_PHOTOS = 800

DIRECTOR_PROMPT = """\
Você é o diretor que assiste ao corte de um vídeo antes de ele ser publicado. Você recebe as fotos de cada cena em
sequência, da esquerda para a direita e de cima para baixo, com o número da cena e o segundo da gravação em cada foto.
Quem montou não viu a gravação de perto: NÃO confie na descrição dele, só no que as fotos mostram.

Pense em quem não conhece o canal e está com o dedo no botão de sair. Para CADA cena, uma nota:
- 0 = nada acontece: personagem parado, ponto de save, menu, mapa, loading, só andar, subir escada ou pegar item, mirar
  sem acertar em nada, escuro demais para entender. A tela que escurece no meio de um golpe especial (só o brilho do golpe
  ou do personagem no escuro, antes do corte) NÃO é escuro sem sentido: é o golpe, e vale muito.
- 1 = fraca: o jogador passa quase a cena toda apanhando, fugindo ou só olhando o boss; luta que não chega a lugar nenhum, começa ou acaba no meio sem dar para entender, repete outra cena melhor,
  ou não tem nada do que o criador pediu.
- 2 = boa: um acontecimento que se entende sozinho e chega a um resultado (o inimigo cai, o obstáculo abre, o lugar novo
  aparece, a conversa diz alguma coisa).
- 3 = forte: quem pulou o resto do vídeo pararia aqui.
O herói é o JOGADOR: cena em que ele ataca, defende bem e vence vale mais do que o boss se exibindo. (Se o pedido quer
derrotas, sustos ou humor, vale o pedido.)
Não seja bonzinho: um vídeo curto só com cenas boas é melhor que um longo com enrolação. Mas luta comum com golpe acertando
e inimigo caindo é cena boa (2), não precisa ser espetacular.

"mortas" nunca inclui o escuro de um golpe especial. "mortas": os pedaços DENTRO da cena (em segundos da gravação, de 1,5 s ou mais) em que nada acontece ou aparece menu, mapa,
inventário ou roda de itens, inclusive no começo e no fim dela. Deixe 1 s de respiro antes da ação e 1 a 2 s de resultado.
Não pique uma luta: pausa de até 3 s entre golpes faz parte, e cada corte no meio custa caro. Corte só o que estraga. Cena nota 0 ou 1 não precisa de "mortas".
"cinematica": a cena é cutscene do jogo, com o jogador fora do controle? "encontro" (antes da luta), "vitoria" (fecha a luta),
"outra", ou "" se é jogada. Golpe especial do jogador com câmera de cinema é jogada. "outra" sem pedido de história é nota 1.
"impacto": o segundo da gravação do golpe mais bonito ou decisivo DO JOGADOR na cena (a foto em que acerta); 0 se não houver.
"o_que": o que se vê, em até 12 palavras.
"menus" (para o vídeo todo, até 3, um de cada tipo): se alguma foto mostra menu, inventário, roda de itens, mapa ou
loja POR CIMA do jogo, o segundo dessa foto ("em") e a caixa em volta do menu, em frações da foto de 0 a 1 ("x", "y" do
canto de cima à esquerda, "w", "h"), só o desenho do menu, sem o texto que muda ao lado. Escolha a foto em que ele aparece
mais nítido. O computador procura o mesmo menu quadro a quadro e corta, mesmo onde ele passou rápido. Nenhum: lista vazia.
"""

DIRECTOR_SCHEMA: dict = {
    "type": "object",
    "properties": {"cenas": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "cena": {"type": "integer"}, "o_que": {"type": "string"}, "nota": {"type": "integer", "enum": [0, 1, 2, 3]},
            "cinematica": {"type": "string", "enum": ["", "encontro", "vitoria", "outra"]}, "impacto": {"type": "number"},
            "mortas": {"type": "array", "items": {
                "type": "object", "properties": {"de": {"type": "number"}, "ate": {"type": "number"}},
                "required": ["de", "ate"], "additionalProperties": False}}},
        "required": ["cena", "o_que", "nota", "cinematica", "impacto", "mortas"], "additionalProperties": False}},
        "menus": {"type": "array", "items": {
            "type": "object", "properties": {k: {"type": "number"} for k in ("em", "x", "y", "w", "h")},
            "required": ["em", "x", "y", "w", "h"], "additionalProperties": False}}},
    "required": ["cenas", "menus"], "additionalProperties": False,
}
DIRECTOR_JSON = ('Responda só com JSON, uma entrada para cada cena: {"cenas": [{"cena": 1, "o_que": "...", "nota": 2, '
                 '"cinematica": "", "impacto": 12.0, "mortas": [{"de": 10.0, "ate": 13.5}]}], '
                 '"menus": [{"em": 33.0, "x": 0.3, "y": 0.15, "w": 0.2, "h": 0.6}]}')


def watch(video: str | Path, items: list[dict], request: str, avoid: str, folder: Path) -> tuple[dict[int, dict], str, list[dict]]:
    """{posição na lista: {"nota", "mortas": [(de, ate)], "o_que"}}, o uso de tokens e os exemplos de menu que ele viu
    ([{"em", "x", "y", "w", "h"}]), para o PC procurar quadro a quadro (analysis/overlay.py)."""
    settings = load_ai_settings()
    usage_ledger.ensure_budget(settings.daily_limit_usd)
    step = max(1.0, round(sum(i["end"] - i["start"] for i in items) / MAX_PHOTOS, 1))
    photos = []
    for number, item in enumerate(items, 1):
        photos += [(t, path, f"CENA {number}") for t, path in
                   sample_frames(video, folder / f"{number}", step, item["start"], item["end"] - item["start"])]
    parts: list[Part] = []
    for text, sheet in build_timeline_sheets(photos, folder / "folhas", title="diretor", ordered=False):
        parts += [TextPart(text), ImagePart(sheet)]
    scenes = "\n".join(f"CENA {n}: {i['start']:.1f} a {i['end']:.1f} s" for n, i in enumerate(items, 1))
    parts.append(TextPart(f"Cenas:\n{scenes}\n\nPedido do criador: {request}\nIgnorar: {avoid or 'nada além de menus e loading'}"))
    result, usage = get_provider(settings).generate_plan(DIRECTOR_PROMPT, parts, DIRECTOR_SCHEMA, DIRECTOR_JSON)
    usage_ledger.record(usage)
    verdicts = {}
    for raw in result.get("cenas", []):
        try:
            index, item = int(raw["cena"]) - 1, items[int(raw["cena"]) - 1]
            dead = [(max(item["start"], float(m["de"])), min(item["end"], float(m["ate"]))) for m in raw.get("mortas", [])]
            if index >= 0:
                verdicts[index] = {"nota": int(raw["nota"]), "o_que": str(raw.get("o_que", ""))[:120],
                                   "cinematica": str(raw.get("cinematica") or ""),
                                   "impacto": float(raw.get("impacto") or 0),
                                   "mortas": [(a, b) for a, b in dead if b - a >= 1.5]}
        except (KeyError, IndexError, TypeError, ValueError):
            continue
    menus = [m for m in result.get("menus") or [] if isinstance(m, dict) and m.get("em")][:3]
    return verdicts, usage.text, menus
