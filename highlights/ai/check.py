"""O fiscal: depois do plano, a IA olha só os trechos escolhidos, com 4 fotos por segundo, procurando o que o
pedido proíbe. Pega o que a barra de vida não mostra (ex.: ser arremessado num modo em que não se perde vida).
Nas mesmas fotos ele diz se a abertura prende e se o final fecha; quem muda o plano é montage.py."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from . import usage as usage_ledger
from .config import load_ai_settings
from .providers import ImagePart, Part, TextPart, get_provider

FPS = 4
COLUMNS, ROWS = 4, 6
MAX_SECONDS = 150  # acima disso (vídeo longo) as fotos custariam caro demais: olha só a abertura e o final

CHECK_PROMPT = """\
Você é o fiscal de um vídeo de jogo. Os trechos já foram escolhidos. Você tem três tarefas: achar, dentro deles, o que o
criador mandou IGNORAR, dizer se a abertura prende e se o final fecha, e marcar os golpes que merecem efeito. Você recebe fotos em sequência, 4 por segundo, da esquerda para a direita e de cima para baixo,
cada uma com o segundo exato escrito no alto (ex.: 1205.25). Compare cada foto com a anterior para entender o movimento.

Golpe sofrido = o personagem do JOGADOR é atingido: é arremessado, cai, rola no chão sem controle, cambaleia, é agarrado
ou tem o corpo jogado para trás, mesmo que a barra de vida não mude e mesmo transformado ou com poder ativo.
NÃO é golpe sofrido: defender ou aparar (espadas se chocando, faíscas, ele continua de pé e firme), esquivar ou rolar de
propósito, atacar, pular, carregar poder, travar espadas. Quem apanha ser o INIMIGO também não conta.

"surra" = ele leva vários golpes seguidos, ou fica caído ou fugindo por 3 s ou mais sem reagir. Marque sempre, mesmo que golpe
sofrido não esteja proibido, menos se o pedido quer mostrar derrotas, sustos ou humor. Um golpe solto não é surra.
Cuidado para não cortar à toa: cada corte parte a luta ao meio. Na dúvida entre apanhar e defender, é defesa.

Marque também, sempre, como "outro": menu, inventário, mapa, pausa ou roda de armas/itens aberta sobre o jogo.

TAREFA 1, "achados". Se o criador não mandou ignorar golpes sofridos ou mortes, eles podem aparecer: não os liste. Responda só o que dá para ver com clareza. Para cada ocorrência: "de" e "ate" em segundos (do instante do impacto até o
personagem se recompor), "tipo" ("golpe sofrido", "morte", "surra" ou "outro") e "o_que" em poucas palavras. Ignore regras sobre
fala ou som: elas não aparecem em fotos. Se não houver nada, devolva a lista vazia.

TAREFA 2, "abertura" e "final". Pense em quem está rolando o feed e não conhece o canal.
- "abertura": o trecho marcado ABRE O VÍDEO prende nos 3 primeiros segundos? Forte = já na primeira foto há ação, perigo,
  impacto, reação ou imagem impressionante. Fraca = andar, esperar, se posicionar, menu, tela escura, nada acontecendo.
  Se for forte, "forte": true, com o número e o início dele. Se não, "trecho" é o número do que abriria melhor (pode ser o
  mesmo, começando mais tarde) e "inicio" é o segundo exato, uma fração antes do impacto. Não use o trecho que fecha.
- "final": o trecho marcado FECHA O VÍDEO termina num ponto marcante e completo? Forte = golpe decisivo, queda do inimigo,
  fuga, explosão, cena cinematográfica ou frase que encerra, com o resultado aparecendo. "fim" é o melhor segundo para
  terminar: se a cena ainda está acontecendo no corte e acaba bem nas fotos depois dele, aponte esse segundo mais tarde;
  se já está bom, repita o segundo do corte. "trecho" é outro número só se aquele encerraria claramente melhor.
- Se o criador disse como o vídeo começa ou termina, forte = cumpre o que ele pediu, e isso vence todo o resto.
- "motivo": o que se vê, em até 8 palavras.

TAREFA 3, "impactos": os golpes do JOGADOR que merecem efeito (câmera lenta ou zoom), no máximo 5, fora das reservas. "em": o
segundo exato da foto em que o golpe acerta. "forca": 3 = decisivo ou espetacular (finalização, golpe especial, aparada
perfeita que vira a luta); 2 = bonito; 1 = comum. Golpe que o criador pediu em câmera lenta ou para fechar o vídeo é 3.
Sem golpes (conversa, corrida, exploração), vale o instante mais forte; se não houver, lista vazia.
"""

CHECK_SCHEMA: dict = {
    "type": "object",
    "properties": {"achados": {"type": "array", "items": {
        "type": "object",
        "properties": {"de": {"type": "number"}, "ate": {"type": "number"},
                       "tipo": {"type": "string", "enum": ["golpe sofrido", "morte", "surra", "outro"]},
                       "o_que": {"type": "string"}},
        "required": ["de", "ate", "tipo", "o_que"], "additionalProperties": False}}},
    "required": ["achados", "abertura", "final", "impactos"], "additionalProperties": False,
}
CHECK_SCHEMA["properties"]["impactos"] = {"type": "array", "items": {
    "type": "object", "properties": {"em": {"type": "number"}, "forca": {"type": "integer", "enum": [1, 2, 3]}},
    "required": ["em", "forca"], "additionalProperties": False}}
for _name, _moment in (("abertura", "inicio"), ("final", "fim")):
    CHECK_SCHEMA["properties"][_name] = {
        "type": "object",
        "properties": {"forte": {"type": "boolean"}, "trecho": {"type": "integer"}, _moment: {"type": "number"},
                       "motivo": {"type": "string"}},
        "required": ["forte", "trecho", _moment, "motivo"], "additionalProperties": False}
CHECK_JSON = ('Responda só com JSON: {"achados": [{"de": 10.0, "ate": 11.5, "tipo": "golpe sofrido", "o_que": "..."}], '
              '"abertura": {"forte": true, "trecho": 1, "inicio": 10.0, "motivo": "..."}, '
              '"final": {"forte": true, "trecho": 3, "fim": 99.5, "motivo": "..."}, "impactos": [{"em": 98.25, "forca": 3}]}')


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


ROLES = {"abertura": "ABRE O VÍDEO", "final": "FECHA O VÍDEO", "meio": "meio do vídeo", "reserva": "reserva, fora do vídeo"}


def _verdict(raw, moment: str, numbers: dict[int, int]) -> dict | None:
    try:
        return {"forte": raw["forte"] is True, "trecho": numbers[int(raw["trecho"])], moment: float(raw[moment]),
                "motivo": str(raw.get("motivo", ""))[:80]}
    except (KeyError, TypeError, ValueError):
        return None


def inspect(video: str | Path, windows: list[dict], avoid: str, request: str, folder: Path,
            peaks=lambda start, end: []) -> tuple[dict, str]:
    """Olha as janelas (montage.windows). Devolve {"achados", "abertura", "final"}, com segundos da live e, em
    "trecho", a posição na lista de trechos + reservas (None se a resposta não servir)."""
    settings = load_ai_settings()
    usage_ledger.ensure_budget(settings.daily_limit_usd)
    parts: list[Part] = []
    for window in windows:
        number, start, end = window["indice"] + 1, window["de"], window["ate"]
        role = ROLES[window["papel"]]
        if len({w["indice"] for w in windows if w["papel"] != "reserva"}) == 1 and window["papel"] != "reserva":
            role = "ABRE e FECHA O VÍDEO (é o único trecho)"
        title = f"TRECHO {number} ({role}): {start:.2f} a {end:.2f} s"
        if end > window["corte"] + 0.05:
            title += f". O corte hoje é em {window['corte']:.2f}: as fotos depois disso ainda NÃO estão no vídeo"
        loud = peaks(start, end)
        if loud:
            title += ". Som mais forte em " + ", ".join(f"{start + p:.1f}" for p in loud)
        parts.append(TextPart(title))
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
        if high >= low and any(low < w["ate"] and high > w["de"] for w in windows):
            found.append({"tipo": raw.get("tipo", "outro"), "de": low, "ate": high, "o_que": str(raw.get("o_que", ""))[:120]})
    hits = []
    for raw in result.get("impactos") or []:
        try:
            hits.append({"em": float(raw["em"]), "forca": int(raw["forca"])})
        except (KeyError, TypeError, ValueError):
            continue
    numbers = {w["indice"] + 1: w["indice"] for w in windows}
    return {"achados": found, "impactos": hits, "abertura": _verdict(result.get("abertura"), "inicio", numbers),
            "final": _verdict(result.get("final"), "fim", numbers)}, usage.text
