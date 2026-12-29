"""O jurado: assiste ao vídeo PRONTO (Short ou longo), com o título, e diz se vale publicar.

O fiscal (check.py) olha a gravação na horizontal, antes do corte vertical, e só ajusta o começo e o fim. Em 25/12/2026
dois Shorts foram agendados prometendo no título um rank que o corte vertical deixou fora da tela, com trechos
escolhidos à mão, que nem passam pelo fiscal. O jurado vê o que o público veria, venham os trechos de onde vierem.
Em 28/12/2026 o Urizen foi ao ar sem contexto e com os golpes sofridos escondidos no corte (a vida "pula"): agora o PC
mede na gravação quanta vida a luta INTEIRA custou, e luta em que se apanhou demais pede para repetir a missão.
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
PHOTOS = 60  # vídeo longo: fotos espalhadas por ele todo
CHECKS = ("promessa_visivel", "legivel", "recompensa", "contexto")
VERSION = 2  # muda quando os critérios mudam: parecer antigo é refeito
BEATEN = 1.5  # barras de vida perdidas na luta inteira: daí para cima reprova e sugere repetir a missão
LIMIT = 2  # defeitos (os CHECKS) que reprovam: com 1 só, até os melhores do canal caíam
PASS = 3   # nota mínima, de 1 a 5

PROMPT = """\
Você é o jurado final de um canal de gameplay sem rosto. Recebe o TÍTULO e fotos do vídeo PRONTO ({kind}),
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
- "contexto": quem nunca viu o canal nem o jogo entende, pelo título e pela tela juntos, quem luta contra quem e POR QUE
  aquilo importa (um chefe com nome e o que aconteceu com ele, o número da tentativa, a vida no fim, uma virada)? Falso se
  parece um pedaço solto: luta comum sem nada em jogo, ou só clarões e efeitos em que não se percebe quem está ganhando.
- "nota": de 1 (ruim) a 5 (excelente), 3 = bom o bastante para publicar.
- "motivo": em até 20 palavras simples, o que mais pesou.
"""
FIELDS = {"acontece": "string", "promessa": "string", "promessa_visivel": "boolean", "legivel": "boolean",
          "recompensa": "boolean", "contexto": "boolean", "nota": "integer", "motivo": "string"}
SCHEMA = {"type": "object", "properties": {k: {"type": v} for k, v in FIELDS.items()}, "required": list(FIELDS),
          "additionalProperties": False}
HINT = ('Responda só com JSON: {"acontece": "...", "promessa": "...", "promessa_visivel": true, "legivel": true, '
        '"recompensa": true, "contexto": true, "nota": 3, "motivo": "..."}')


class Refused(RuntimeError):
    """O jurado reprovou: o vídeo fica pronto, mas não é publicado sozinho."""


def _shape(video: Path) -> tuple[bool, float]:
    """(é vertical?, segundos)"""
    out = subprocess.run([shutil.which("ffprobe") or "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:format=duration", "-of", "json", str(video)], capture_output=True, text=True).stdout
    data = json.loads(out)
    return data["streams"][0]["height"] > data["streams"][0]["width"], float(data["format"]["duration"])


def sheets(video: Path, folder: Path, vertical: bool = True, seconds: float = 0.0) -> list[Path]:
    from PIL import Image, ImageDraw

    from ..export.covers import _font
    if vertical:
        fps, width, height, columns, rows, quick = FPS, WIDTH, HEIGHT, COLUMNS, ROWS, ["-t", str(MAX_SECONDS)]
    else:
        fps, width, height, columns, rows, quick = PHOTOS / max(seconds, 1), 400, 225, 4, 5, ["-skip_frame", "nokey"]
    raw = subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-v", "error", *quick, "-i", str(video), "-an",
                          "-vf", f"fps={fps:.5f},scale={width}:{height}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    size, font, found = width * height * 3, _font(20), []
    photos = [raw[i:i + size] for i in range(0, len(raw) // size * size, size)]
    for first in range(0, len(photos), columns * rows):
        batch = photos[first:first + columns * rows]
        sheet = Image.new("RGB", (columns * width, (len(batch) + columns - 1) // columns * height))
        draw = ImageDraw.Draw(sheet)
        for index, photo in enumerate(batch):
            x, y = index % columns * width, index // columns * height
            sheet.paste(Image.frombytes("RGB", (width, height), photo), (x, y))
            draw.text((x + 6, y + 4), f"{(first + index) / fps:.1f} s", font=font, fill=(255, 230, 0), stroke_width=3,
                      stroke_fill=(0, 0, 0))
        found.append(folder / f"jurado-{len(found) + 1:02d}.jpg")
        sheet.save(found[-1], "JPEG", quality=85)
    if not found:
        raise RuntimeError("não consegui ler as fotos do vídeo")
    return found


def beaten(verdict: dict) -> bool:
    return (verdict.get("luta") or {}).get("perdida", 0) >= BEATEN


def approved(verdict: dict) -> bool:
    """Apanhar demais reprova sozinho: foi o que o dono pediu em 29/12/2026, para jogar de novo e publicar a luta melhor.
    Não é regra tirada das views: o Dohatsu (1.290 views) custou 1,7 barra, tanto quanto o Urizen (21 no longo)."""
    if beaten(verdict):
        return False
    return sum(not verdict.get(k, True) for k in CHECKS) < LIMIT and verdict["nota"] >= PASS


def judge(video: str | Path, title: str) -> dict:
    """Assiste ao vídeo pronto. Levanta erro se a IA não responder direito."""
    settings = load_ai_settings()
    usage_ledger.ensure_budget(settings.daily_limit_usd)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        vertical, seconds = _shape(Path(video))
        kind = "Short vertical, 2 fotos por segundo" if vertical else \
            "vídeo longo na horizontal, fotos espalhadas pelo vídeo todo: o que acontece entre elas não é defeito"
        parts: list[Part] = [TextPart(f"TÍTULO: {title}")] + [
            ImagePart(p) for p in sheets(Path(video), Path(folder), vertical, seconds)]
        raw, usage = get_provider(settings).generate_plan(PROMPT.replace("{kind}", kind), parts, SCHEMA, HINT)
    usage_ledger.record(usage)
    if any(not isinstance(raw.get(k), bool) for k in CHECKS):
        raise RuntimeError("a resposta do jurado veio incompleta")
    verdict = {k: str(raw.get(k, ""))[:200] for k in ("acontece", "promessa", "motivo")}
    verdict |= {k: raw[k] for k in CHECKS}
    verdict["nota"] = min(5, max(1, int(raw["nota"])))
    return {**verdict, "aprovado": approved(verdict), "uso": usage.text}


def _bar(live: Path, game: str) -> dict | None:
    """Onde fica a barra de vida: a desta live, ou a de outra live do mesmo jogo (a interface não muda de lugar)."""
    from ..analysis import health
    if own := health.cached_bar(live):
        return own
    for asked in sorted(live.parent.glob("*/cortes/*/pedido.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        found = health.cached_bar(asked.parents[2])
        if found and game and game == _game(asked.parent):
            return found
    return None


def _game(folder: Path) -> str:
    try:
        return str(json.loads((folder / "pedido.json").read_text(encoding="utf-8")).get("jogo") or "").strip().lower()
    except (OSError, ValueError):
        return ""


def fight(folder: Path) -> dict | None:
    """Quanta vida custou a luta inteira, medida na gravação original: o corte esconde os golpes, a barra não.
    None quando não dá para medir (sem barra, gravação apagada, trechos de várias lutas)."""
    from ..analysis import health
    try:
        path = folder / "revisao.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            items = [data["items"][i] for i in data["kept"]]
        else:
            items = json.loads((folder / "ia-plan.json").read_text(encoding="utf-8"))["approved"]
        items = [i for i in items if i.get("kind") != "amostra"]
        video = json.loads((folder / "project.json").read_text(encoding="utf-8"))["video_path"]
        if not items or any(i.get("source") not in (None, "", video) for i in items) or not Path(video).exists():
            return None
        # A luta é a do último trecho: volta enquanto os trechos vêm logo antes dele (um vídeo pode ter a missão toda antes).
        items.sort(key=lambda i: i["start"])
        first, end = items[-1]["start"], items[-1]["end"]
        for item in reversed(items[:-1]):
            if first - item["end"] > 90:
                break
            first = item["start"]
        box = _bar(folder.parent.parent, _game(folder)) if folder.parent.name == "cortes" else None
        return health.beaten(health.fight_life(video, first - health.LOOK_BACK, end, box), first) if box else None
    except Exception as error:
        from ..log import problem
        problem("jurado.vida", error, pasta=folder.name)
        return None


def verdict_for(folder: Path, video: str | Path, title: str) -> dict | None:
    """O parecer deste vídeo com este título: o guardado, ou um novo. None se o jurado não conseguiu ver."""
    if os.environ.get("PAJAU_JURADO") == "0":
        return None
    video, path = Path(video), folder / FILE
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved["video"] == video.name and saved["titulo"] == title and saved.get("v") == VERSION:
            return saved
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        found = {"v": VERSION, "video": video.name, "titulo": title, **judge(video, title), "luta": fight(folder)}
        found["aprovado"] = approved(found)
        found["repetir"] = beaten(found)
    except Exception as error:
        from ..log import problem
        problem("ia.jurado", error, pasta=folder.name)
        return None
    path.write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
    return found


def note(verdict: dict | None) -> str:
    """A linha que aparece na tela Pronto."""
    if verdict is None:
        return "⚠️ O jurado não conseguiu assistir a este vídeo: confira antes de publicar." \
            if os.environ.get("PAJAU_JURADO") != "0" else ""
    if verdict["aprovado"]:
        return f"Jurado: aprovado, nota {verdict['nota']} de 5. {verdict['motivo']}"
    why = [] if verdict["promessa_visivel"] else [f"o título promete “{verdict['promessa']}” e isso não aparece bem na tela"]
    why += [] if verdict["legivel"] else ["não dá para acompanhar o jogador"]
    why += [] if verdict["recompensa"] else ["falta um desfecho que valha a espera"]
    why += [] if verdict.get("contexto", True) else ["quem não conhece o canal não entende o que está em jogo"]
    if verdict.get("repetir"):
        lost = f"{verdict['luta']['perdida']:.1f}".replace(".", ",")
        why.append(f"você apanhou muito: a luta inteira custou {lost} barras de vida")
        return f"⚠️ Jurado: não publicaria (nota {verdict['nota']} de 5). " + "; ".join(why + [verdict["motivo"].rstrip(".")]) + \
            ". 🔁 Sugestão: jogue esta missão de novo e use a tentativa melhor."
    return f"⚠️ Jurado: não publicaria (nota {verdict['nota']} de 5). " + "; ".join(why + [verdict["motivo"]])


def require(folder: Path, video: str | Path, title: str) -> None:
    """Para o envio sem clique: levanta Refused se o jurado reprovou. Se ele não conseguiu ver, o envio segue."""
    verdict = verdict_for(folder, video, title)
    if verdict and not verdict["aprovado"]:
        raise Refused(note(verdict) + " Não foi publicado: troque os trechos ou publique pelo botão da tela Pronto.")
