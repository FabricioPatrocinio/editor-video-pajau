"""Barra de vida do boss (#48): o instante exato do golpe final, para o corte nunca acabar antes dele.

A IA diz uma vez por live onde a barra fica (ai/hud.py); o PC mede a barra em volta dos trechos escolhidos.
O boss caiu quando a barra some e não volta: nos escuros de golpe especial e na troca de fase ela some por uns 3 s,
e quando o jogador morre ela volta cheia na nova tentativa (essa morte é medida na barra do jogador).
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from . import health

FILE = "barra-boss.json"
GONE = 15.0  # sumida por mais que isto, e sem o jogador ter morrido: o boss caiu
AROUND = 20.0  # mede 20 s antes e depois de cada trecho: o golpe final pode estar logo depois do fim escolhido
SEEN = 0.6  # parte dos 20 s antes de sumir em que a barra precisa estar à vista: senão é menu ou cenário da mesma cor
VERSION = 2  # 2: a barra mais grossa (vida), e não a fina colada nela (postura)
TRIES = 3  # vezes por live que a IA procura a barra antes de desistir (cada vez numa foto de outro pedido)


def _read(live: Path) -> dict:
    try:
        return json.loads((live / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _life(video: str | Path, item: dict, rough: dict) -> dict:
    """Vida e postura ficam coladas, e a IA pode apontar a errada: das barras em volta, a vida é a mais grossa."""
    length = item["end"] - item["start"]
    bars = health.stripes(video, [item["start"] + length * part for part in (0.25, 0.4, 0.5, 0.6, 0.75)], rough)
    return max(bars, key=lambda bar: bar["h"]) if bars else rough


def find_box(video: str | Path, live: Path, items: list[dict], notes: list[str]) -> dict | None:
    """A caixa da barra do boss nesta live: guardada, ou a IA olha uma foto do trecho mais longo."""
    data = _read(live)
    if data.get("w") and data.get("v") == VERSION:
        return {k: data[k] for k in ("x", "y", "w", "h")}
    if not items:
        return None
    longest = max(items, key=lambda i: i["end"] - i["start"])
    moment = (longest["start"] + longest["end"]) / 2
    if data.get("w"):  # guardada pela versão que podia pegar a postura: corrige no PC, sem perguntar à IA
        box = _life(video, longest, {k: data[k] for k in ("x", "y", "w", "h")})
        (live / FILE).write_text(json.dumps({**box, "v": VERSION, "medidas": {}}), encoding="utf-8")
        return box
    if data.get("tentativas", 0) >= TRIES:
        return None
    from ..ai.hud import locate_boss_bar
    frame = live / "barra-boss.jpg"
    subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-y", "-v", "error", "-ss", f"{moment:.2f}", "-i", str(video),
                    "-frames:v", "1", "-vf", "scale=1280:-2", "-q:v", "3", str(frame)], check=True)
    rough, usage = locate_boss_bar(frame)
    notes.append(f"Barra do boss: {usage}")
    box = _life(video, longest, rough) if rough else None
    (live / FILE).write_text(json.dumps({**box, "v": VERSION, "medidas": {}} if box else {"tentativas": data.get("tentativas", 0) + 1}),
                             encoding="utf-8")
    return box


def fall(series: list[tuple[float, float]], deaths: list[float]) -> float | None:
    """O segundo em que a barra, que estava à vista, some e não volta em GONE s (e não por uma morte do jogador)."""
    gone, shown = None, 0

    def in_view(moment: float) -> bool:
        before = [value > 0.02 for t, value in series if moment - AROUND <= t < moment]
        return sum(before) >= SEEN * len(before)

    for t, value in series:
        if value > 0.02:
            gone, shown = None, shown + 1
        elif gone is None and shown >= 2 * health.FPS:
            gone = t
            if any(-3 <= t - d <= 3 for d in deaths):  # a tela de morte esconde a barra; ela volta na nova tentativa
                gone, shown = None, 0
        if gone is not None and t - gone >= GONE:
            if in_view(gone):
                return round(gone, 2)
            gone, shown = None, 0
    return None


def falls(video: str | Path, live: Path, items: list[dict], deaths: list[float], notes: list[str]) -> list[float]:
    """Os golpes finais de boss em volta dos trechos. Cada medição fica guardada na live."""
    try:
        box = find_box(video, live, [i for i in items if not i.get("cinematic")], notes)
    except Exception as error:
        from ..log import problem
        problem("barra do boss", error, pasta=live.name)
        return []
    if not box:
        return []
    data = _read(live)
    known = data.setdefault("medidas", {})
    found = set()
    for item in items:
        start, end = max(0.0, item["start"] - AROUND), item["end"] + AROUND
        key = f"{start:.1f}-{end:.1f}"
        if key not in known:
            moment = fall(health.measure_fill(video, start, end, box), deaths)
            known[key] = moment
        if known[key] is not None:
            found.add(known[key])
    (live / FILE).write_text(json.dumps(data), encoding="utf-8")
    return sorted(found)
