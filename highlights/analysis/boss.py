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
VERSION = 3  # 3: largura da IA e altura votada foto a foto (a 2 às vezes pegava o cenário ou encurtava a barra)
TRIES = 3  # vezes por live que a IA procura a barra antes de desistir (cada vez numa foto de outro pedido)


def _read(live: Path) -> dict:
    try:
        return json.loads((live / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _life(video: str | Path, item: dict, rough: dict) -> dict:
    """Vida e postura ficam coladas, e a IA pode apontar a errada: das barras em volta, a vida é a mais grossa.
    Cada foto vota sozinha e só vale se a maioria concordar (num quadro só, o cenário da mesma cor parecia uma barra).
    O começo e a largura são os da IA: o que se vê cheio é só a vida que resta, não a barra inteira."""
    length = item["end"] - item["start"]
    votes = []
    for part in (0.15, 0.3, 0.4, 0.5, 0.6, 0.7, 0.85):
        bars = [bar for bar in health.stripes(video, [item["start"] + length * part], rough)
                if bar["h"] <= 3 * rough["h"] and abs(bar["x"] - rough["x"]) <= 0.1 * rough["w"]]
        if bars:
            votes.append(max(bars, key=lambda bar: bar["h"]))
    best: list[dict] = []
    for vote in votes:
        same = [v for v in votes if abs(v["y"] + v["h"] / 2 - vote["y"] - vote["h"] / 2) <= 0.4 * vote["h"]]
        best = max(best, same, key=len)
    if len(best) < 3 or 2 * len(best) <= len(votes):
        return dict(rough)
    middle = lambda key: sorted(v[key] for v in best)[len(best) // 2]
    return {**rough, "y": middle("y"), "h": middle("h")}


def find_box(video: str | Path, live: Path, items: list[dict], notes: list[str]) -> dict | None:
    """A caixa da barra do boss nesta live: guardada, ou a IA olha uma foto do trecho mais longo."""
    data = _read(live)
    if data.get("w") and data.get("v") == VERSION:
        return {k: data[k] for k in ("x", "y", "w", "h")}
    if not items:
        return None
    longest = max(items, key=lambda i: i["end"] - i["start"])
    moment = (longest["start"] + longest["end"]) / 2
    if data.get("w") and "v" not in data:  # a da IA, sem correção: corrige no PC. A da versão 2 pergunta de novo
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


def dominance(series: list[tuple[float, float]], banned: list[tuple[float, float]], most: int = 3) -> list[dict]:
    """As janelas de 10 a 40 s em que o boss mais perdeu vida por segundo, sem nada proibido dentro (golpe sofrido, morte)
    e com a barra à vista (#53): [{"start", "end", "tirou" (0 a 1 da barra)}]. Só conta o que passa de 4% da barra."""
    level: dict[int, list[float]] = {}
    for t, value in series:
        if value > 0.02:
            level.setdefault(int(t), []).append(value)
    life = {t: sorted(values)[len(values) // 2] for t, values in level.items()}
    if len(life) < 0.5 * len({int(t) for t, _ in series}):  # barra quase nunca à vista: não é a barra do boss
        return []
    options = []
    for a in sorted(life):
        for length in range(10, 41, 5):
            b = a + length
            if b not in life or any(low < b and a < high for low, high in banned):
                continue
            inside = [life[t] for t in range(a, b + 1) if t in life]
            lost = life[a] - life[b]
            if len(inside) < 0.6 * length or lost < 0.04 or max(inside) > life[a] + 0.05:  # encheu no meio: outra fase
                continue
            options.append({"start": float(a), "end": float(b), "tirou": round(lost, 3)})
    best = []
    for option in sorted(options, key=lambda o: -o["tirou"] / (o["end"] - o["start"]) ** 0.4):
        if all(option["end"] <= o["start"] or o["end"] <= option["start"] for o in best):
            best.append(option)
        if len(best) == most:
            break
    return sorted(best, key=lambda o: o["start"])


def dominate(video: str | Path, live: Path, spans: list[tuple[float, float]], banned: list[tuple[float, float]],
             notes: list[str]) -> list[dict]:
    """As janelas de domínio nos trechos de boss, medidas no PC."""
    box = find_box(video, live, [{"start": a, "end": b} for a, b in spans], notes) if spans else None
    return [w for a, b in spans for w in dominance(health.measure_fill(video, a, b, box), banned)] if box else []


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
