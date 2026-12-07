"""Capa de live de zeramento: a série sempre reconhecível. "ZERANDO ONIMUSHA" grande em português, a linha em inglês
embaixo, a etiqueta "PART 3" no topo e, se quiser, o modo ("MODO CARNIFICINA") e o nome do jogo em japonês.

As cenas vêm dos melhores momentos de um vídeo já analisado (ou de pontos espalhados pela live, se for novo). A IA só
escolhe as cenas e traduz o nome do jogo para o japonês, uma vez por jogo (fica guardado em data/series.json).
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from .covers import COLORS, make_covers, scene_candidates

MEMORY = Path("data") / "series.json"  # {"onimusha: way of the sword": {"jogo": ..., "parte": 3, "japones": "鬼武者"}}
ENGLISH = "FULL GAME PLAYTHROUGH"


def short_name(game: str) -> str:
    """O nome que cabe grande na capa: "Onimusha: Way of the Sword" vira "Onimusha"."""
    return re.split(r"\s*[:|–—]\s*|\s+-\s+", game.strip())[0] or game.strip()


def main_text(game: str) -> str:
    return f"ZERANDO *{short_name(game).upper()}*"


def tag(part: int) -> str:
    return f"PART {part}"


def slug(game: str, part: int) -> str:
    plain = unicodedata.normalize("NFKD", game).encode("ascii", "ignore").decode().lower()
    return f"{re.sub(r'[^a-z0-9]+', '-', plain).strip('-') or 'jogo'}-parte-{part}"


def _memory() -> dict:
    try:
        return json.loads(MEMORY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def remembered(game: str) -> dict:
    return _memory().get(game.strip().lower(), {})


def last_game() -> dict:
    """O jogo da última capa feita, para a tela já abrir preenchida com a próxima parte."""
    games = list(_memory().values())
    return games[-1] if games else {}


def _write(data: dict) -> None:
    MEMORY.parent.mkdir(parents=True, exist_ok=True)
    MEMORY.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def remember(game: str, part: int, japanese: str, mode: str = "") -> None:
    data = _memory()
    old = data.pop(game.strip().lower(), {})  # o último usado fica no fim
    data[game.strip().lower()] = {**old, "jogo": game.strip(), "parte": part, "japones": japanese, "modo": mode}
    _write(data)


def remember_style(game: str, font: str, color: str) -> None:
    """Fonte e cor escolhidas numa capa viram o estilo da série: as próximas partes já saem assim."""
    data = _memory()
    entry = data.setdefault(game.strip().lower(), {"jogo": game.strip()})
    entry["estilo"] = {"font": font, "color": color}
    _write(data)


def japanese_name(game: str) -> tuple[str, str]:
    """O nome oficial do jogo no Japão (pela IA). Devolve (nome, uso de tokens)."""
    from ..ai import usage as usage_ledger
    from ..ai.config import load_ai_settings
    from ..ai.providers import TextPart, get_provider
    settings = load_ai_settings()
    usage_ledger.ensure_budget(settings.daily_limit_usd)
    schema = {"type": "object", "properties": {"nome": {"type": "string"}}, "required": ["nome"], "additionalProperties": False}
    result, usage = get_provider(settings).generate_plan(
        "Diga o nome principal do jogo no Japão, em japonês, sem o subtítulo (\"Onimusha: Way of the Sword\" -> 鬼武者). "
        "Se não souber o nome oficial, escreva o nome principal em katakana. Só o nome, curto.",
        [TextPart(game)], schema, 'Responda só com JSON: {"nome": "鬼武者"}')
    usage_ledger.record(usage)
    return str(result.get("nome", "")).strip()[:30], usage.text


def moments(video: str | Path, output: Path, duration: float) -> list[dict]:
    """Onde procurar as cenas: os trechos mais fortes de uma análise deste vídeo, ou pontos espalhados pela live."""
    name = Path(str(video).replace("\\", "/")).name
    for project in output.glob("*/project.json"):
        try:
            same = Path(json.loads(project.read_text(encoding="utf-8"))["video_path"].replace("\\", "/")).name == name
            found = json.loads((project.parent / "candidates.json").read_text(encoding="utf-8")) if same else []
        except (OSError, ValueError, KeyError):
            continue
        best = sorted(found, key=lambda c: -float(c.get("score", 0)))[:12]
        if best:  # até 30 s do meio de cada trecho: as cenas boas e sem ler a live toda
            return [{"start": max(c["start"], (c["start"] + c["end"]) / 2 - 15), "end": min(c["end"], (c["start"] + c["end"]) / 2 + 15)}
                    for c in sorted(best, key=lambda c: c["start"])]
    step = duration * 0.9 / 16
    return [{"start": duration * 0.05 + i * step, "end": duration * 0.05 + i * step + 6} for i in range(16)]


def _duration(video: str | Path) -> float:
    from ..download.youtube import probe_video
    return float(probe_video(Path(video))["duration"])


def make(video: str | Path, game: str, part: int, japanese: str, output: Path, notes: list[str], mode: str = "") -> Path:
    """Faz as 3 capas da parte e devolve a pasta delas (output/capas-de-live/<jogo>-parte-N)."""
    from ..ai.config import env_flag
    folder = output / "capas-de-live" / slug(game, part)
    items = moments(video, output, _duration(video))
    scenes = scene_candidates(video, items, folder / "capas" / "cenas")
    ideas: list[dict] = []
    if scenes and env_flag("PAJAU_CAPA_IA", True):
        try:
            from ..ai.covers_ai import pick_covers
            ideas, usage = pick_covers(scenes, folder / "capas" / "cenas",
                                       f"Live zerando {game}, parte {part}. O texto já é fixo (ZERANDO {short_name(game)}): "
                                       "escolha cenas fortes do jogo, o lado do texto, o foco e a cor.")
            if ideas:
                notes.append(f"Cenas escolhidas pela IA · {usage}")
        except Exception as error:
            from ..log import problem
            problem("ia.capa-live", error)
            notes.append(f"Cenas escolhidas sem a IA ({error})")
    if not ideas:
        spread = sorted(scenes, key=lambda s: s["time"])  # uma do começo, uma do meio e uma do fim da live
        picked = [spread[i * (len(spread) - 1) // 2] for i in range(3)] if len(spread) >= 3 else spread
        ideas = [{"time": s["time"], "side": side, "why": "uma das cenas mais nítidas e coloridas"}
                 for s, side in zip(picked, ("direita", "esquerda", "direita"))]
    style, used = remembered(game).get("estilo"), set()
    for idea in ideas:
        idea["text"] = main_text(game)
        if idea.get("side") not in ("esquerda", "direita"):  # embaixo não cabe a linha em inglês e o japonês
            idea["side"] = "direita" if float(idea.get("focus") or 0.5) < 0.5 else "esquerda"
        if style:  # a série já tem estilo: as 3 opções com a mesma fonte e cor, só a cena muda
            idea.update(font=style["font"], color=style["color"])
            continue
        if idea.get("color") not in COLORS or idea["color"] in used:  # cada opção com uma cor
            idea["color"] = next(c for c in COLORS if c not in used)
        used.add(idea["color"])
    serie = {"jogo": game, "parte": part, "etiqueta": tag(part), "modo": mode, "ingles": ENGLISH, "japones": japanese,
             "video": str(video)}
    make_covers(video, ideas, items, folder / "capas", "16:9", serie=serie)
    remember(game, part, japanese, mode)
    return folder


def video_of(folder: Path) -> str:
    try:
        return json.loads((folder / "capas" / "capas.json").read_text(encoding="utf-8"))["serie"]["video"]
    except (OSError, ValueError, KeyError) as error:
        raise FileNotFoundError(folder) from error


def parts(output: Path, game: str) -> list[dict]:
    """As partes já feitas deste jogo, em ordem: [{"parte", "pasta", "capa"}] (capa = a escolhida)."""
    found = []
    for path in (output / "capas-de-live").glob("*/capas/capas.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["serie"]["jogo"].strip().lower() != game.strip().lower():
                continue
            cover = data["covers"][int(data.get("selected", 1)) - 1]["path"]
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            continue
        found.append({"parte": int(data["serie"]["parte"]), "pasta": path.parent.parent, "capa": cover})
    return sorted(found, key=lambda p: p["parte"])


def latest(output: Path) -> Path | None:
    found = sorted((output / "capas-de-live").glob("*/capas/capas.json"), key=lambda p: p.stat().st_mtime)
    return found[-1].parent.parent if found else None

