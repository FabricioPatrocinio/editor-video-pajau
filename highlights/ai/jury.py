"""O jurado do Short: assiste ao vídeo vertical PRONTO, com o título, e diz se vale publicar.

O fiscal (check.py) olha a gravação na horizontal, antes do corte vertical, e só ajusta o começo e o fim. Em 25/12/2026
dois Shorts foram agendados prometendo no título um rank que o corte vertical deixou fora da tela, com trechos
escolhidos à mão, que nem passam pelo fiscal. O jurado vê o que o público veria, venham os trechos de onde vierem.
Reprovado não é publicado sozinho; a pessoa ainda pode publicar pelo botão da tela Pronto."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import usage as usage_ledger
from .config import load_ai_settings
from .providers import ImagePart, Part, TextPart, get_provider

FILE = "jurado.json"
FPS, COLUMNS, ROWS = 2, 7, 3
WIDTH, HEIGHT = 216, 384
MAX_SECONDS = 90
LIMIT = 2  # defeitos (promessa, clareza, recompensa) que reprovam: com 1 só, até os melhores do canal caíam
PASS = 3   # nota mínima, de 1 a 5

PROMPT = """\
Você é o jurado final de um canal de gameplay sem rosto. Recebe o TÍTULO e fotos do Short vertical PRONTO, 2 por segundo,
em ordem (da esquerda para a direita, de cima para baixo), cada uma com o segundo no alto. É o que o público vê no
celular. Julgue como quem rola o feed e não conhece o canal, só pelo que aparece: não complete com o que você sabe do
jogo nem com o que o título diz.
As fotos são pequenas e paradas: o vídeo de verdade é grande, nítido e em movimento. O jogo numa faixa com fundo borrado
em cima e embaixo é o formato do canal. Nada disso é defeito, nem imagem escura ou clara que ainda se entende.

- "acontece": o que se vê, em uma frase.
- "promessa": a promessa PRINCIPAL do título, uma só: o assunto do vídeo. "Goliath caiu com o Vergil quase morto" promete
  o Goliath caindo; a vida baixa é detalhe. "Vergil no rank SSS contra demônios" promete o rank SSS.
- "promessa_visivel": a promessa principal aparece na tela? Se ela é um rank, número ou medidor, ele tem que estar inteiro
  e legível em parte do vídeo, não cortado na borda. O que nenhum vídeo mostra (o número da tentativa, "sem dó") não conta.
- "legivel": dá para acompanhar a luta? Falso só se, na maior parte do vídeo, o personagem do jogador está fora do
  quadro ou coberto, a ponto de não se saber o que acontece. Sumir por um instante atrás do chefe ou de um golpe é normal.
- "recompensa": o vídeo chega a um desfecho que vale a espera: um chefe ou inimigo marcante derrotado (cair, se desfazer ou
  sumir num clarão conta), um golpe final, uma virada? Matar inimigos comuns, iguais a tantos outros, não é recompensa.
- "nota": de 1 (ruim) a 5 (excelente), 3 = bom o bastante para publicar.
- "motivo": em até 20 palavras simples, o que mais pesou.
"""
FIELDS = {"acontece": "string", "promessa": "string", "promessa_visivel": "boolean", "legivel": "boolean",
          "recompensa": "boolean", "nota": "integer", "motivo": "string"}
SCHEMA = {"type": "object", "properties": {k: {"type": v} for k, v in FIELDS.items()}, "required": list(FIELDS),
          "additionalProperties": False}
HINT = ('Responda só com JSON: {"acontece": "...", "promessa": "...", "promessa_visivel": true, "legivel": true, '
        '"recompensa": true, "nota": 3, "motivo": "..."}')


class Refused(RuntimeError):
    """O jurado reprovou: o vídeo fica pronto, mas não é publicado sozinho."""


def sheets(video: Path, folder: Path) -> list[Path]:
    from PIL import Image, ImageDraw

    from ..export.covers import _font
    raw = subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-v", "error", "-t", str(MAX_SECONDS), "-i", str(video), "-an",
                          "-vf", f"fps={FPS},scale={WIDTH}:{HEIGHT}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    size, font, found = WIDTH * HEIGHT * 3, _font(20), []
    photos = [raw[i:i + size] for i in range(0, len(raw) // size * size, size)]
    for first in range(0, len(photos), COLUMNS * ROWS):
        batch = photos[first:first + COLUMNS * ROWS]
        sheet = Image.new("RGB", (COLUMNS * WIDTH, (len(batch) + COLUMNS - 1) // COLUMNS * HEIGHT))
        draw = ImageDraw.Draw(sheet)
        for index, photo in enumerate(batch):
            x, y = index % COLUMNS * WIDTH, index // COLUMNS * HEIGHT
            sheet.paste(Image.frombytes("RGB", (WIDTH, HEIGHT), photo), (x, y))
            draw.text((x + 6, y + 4), f"{(first + index) / FPS:.1f} s", font=font, fill=(255, 230, 0), stroke_width=3,
                      stroke_fill=(0, 0, 0))
        found.append(folder / f"jurado-{len(found) + 1:02d}.jpg")
        sheet.save(found[-1], "JPEG", quality=85)
    if not found:
        raise RuntimeError("não consegui ler as fotos do vídeo")
    return found


def approved(verdict: dict) -> bool:
    return sum(not verdict[k] for k in ("promessa_visivel", "legivel", "recompensa")) < LIMIT and verdict["nota"] >= PASS


def judge(video: str | Path, title: str) -> dict:
    """Assiste ao vídeo pronto. Levanta erro se a IA não responder direito."""
    settings = load_ai_settings()
    usage_ledger.ensure_budget(settings.daily_limit_usd)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        parts: list[Part] = [TextPart(f"TÍTULO: {title}")] + [ImagePart(p) for p in sheets(Path(video), Path(folder))]
        raw, usage = get_provider(settings).generate_plan(PROMPT, parts, SCHEMA, HINT)
    usage_ledger.record(usage)
    if any(not isinstance(raw.get(k), bool) for k in ("promessa_visivel", "legivel", "recompensa")):
        raise RuntimeError("a resposta do jurado veio incompleta")
    verdict = {k: str(raw.get(k, ""))[:200] for k in ("acontece", "promessa", "motivo")}
    verdict |= {k: raw[k] for k in ("promessa_visivel", "legivel", "recompensa")}
    verdict["nota"] = min(5, max(1, int(raw["nota"])))
    return {**verdict, "aprovado": approved(verdict), "uso": usage.text}


def verdict_for(folder: Path, video: str | Path, title: str) -> dict | None:
    """O parecer deste vídeo com este título: o guardado, ou um novo. None se o jurado não conseguiu ver."""
    if os.environ.get("PAJAU_JURADO") == "0":
        return None
    video, path = Path(video), folder / FILE
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved["video"] == video.name and saved["titulo"] == title:
            return saved
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        found = {"video": video.name, "titulo": title, **judge(video, title)}
    except Exception as error:
        from ..log import problem
        problem("ia.jurado", error, pasta=folder.name)
        return None
    path.write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
    return found


def note(verdict: dict | None) -> str:
    """A linha que aparece na tela Pronto."""
    if verdict is None:
        return "⚠️ O jurado não conseguiu assistir a este Short: confira antes de publicar." \
            if os.environ.get("PAJAU_JURADO") != "0" else ""
    if verdict["aprovado"]:
        return f"Jurado: aprovado, nota {verdict['nota']} de 5. {verdict['motivo']}"
    why = [] if verdict["promessa_visivel"] else [f"o título promete “{verdict['promessa']}” e isso não aparece bem na tela"]
    why += [] if verdict["legivel"] else ["não dá para acompanhar o jogador"]
    why += [] if verdict["recompensa"] else ["falta um desfecho que valha a espera"]
    return f"⚠️ Jurado: não publicaria (nota {verdict['nota']} de 5). " + "; ".join(why + [verdict["motivo"]])


def require(folder: Path, video: str | Path, title: str) -> None:
    """Para o envio sem clique: levanta Refused se o jurado reprovou. Se ele não conseguiu ver, o envio segue."""
    verdict = verdict_for(folder, video, title)
    if verdict and not verdict["aprovado"]:
        raise Refused(note(verdict) + " Não foi publicado: troque os trechos ou publique pelo botão da tela Pronto.")
