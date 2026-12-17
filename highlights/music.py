"""Música para o Short (#62): o ritmo que encaixa nos cortes e golpes, para parecer um videoclipe.

O TikTok não deixa programas porem música no vídeo: ela entra pelo app, da biblioteca de sons dele (que muda todo dia e
não tem lista pública para programas). Então o Pajau faz a parte que dá para medir: em que segundos o Short corta e
os golpes acertam, qual BPM faz a batida cair neles, onde a música deve começar e onde fica o momento mais forte. Tudo no
PC, sem IA. O que buscar nos Sons sai do tipo de Short.
"""
from __future__ import annotations

from .learn import timeline

SLOWEST, FASTEST = 70, 170
CLOSE = 0.08  # segundos: até aqui de uma batida, o corte "cai na batida"


def moments(items: list[dict]) -> tuple[list[float], float, float | None]:
    """Os cortes e golpes do Short no tempo do vídeo final, a duração e o golpe mais forte (o lugar do drop)."""
    line = timeline(items)
    if not line:
        return [], 0.0, None
    cuts = [s["de"] for s in line[1:]]
    hits = [s["impacto"] for s in line if s["impacto"] is not None]
    strongest = next((s["impacto"] for s in reversed(line) if s["impacto"] is not None), None)
    return sorted(set(round(t, 2) for t in cuts + hits)), line[-1]["ate"], strongest


def fit(points: list[float]) -> dict:
    """O BPM e o começo da música em que mais cortes e golpes caem na batida. Empate: o mais perto de 120."""
    if len(points) < 2:
        return {}
    best = None
    for bpm in range(SLOWEST, FASTEST + 1):
        period = 60.0 / bpm
        for step in range(int(period / 0.02)):
            offset = step * 0.02
            on = sum(1 for t in points if abs((t - offset) / period - round((t - offset) / period)) * period <= CLOSE)
            key = (on, -abs(bpm - 120))
            if best is None or key > best[0]:
                best = (key, bpm, offset)
    (on, _), bpm, offset = best
    return {"bpm": bpm, "inicio": round(offset, 2), "na_batida": on, "total": len(points)}


def mood(review: dict) -> dict:
    """O clima e o que buscar nos Sons do TikTok, pelo tipo de Short."""
    kinds = " ".join(str(i.get("kind", "")) + " " + str(i.get("reason", "")) for i in review.get("items", [])).lower()
    if review.get("estilo"):
        return {"clima": "agressivo e marcado, para golpe limpo", "buscar": ["phonk", "drift phonk", "aggressive phonk"]}
    if review.get("tutorial"):
        return {"clima": "leve, sem disputar com o texto", "buscar": ["lofi beat", "chill instrumental"]}
    if "boss" in kinds or "vitoria" in kinds:
        return {"clima": "épico, que cresce até o golpe final", "buscar": ["epic trap", "japanese trap", "epic orchestral"]}
    return {"clima": "rápido, para sequência de golpes", "buscar": ["phonk", "trap beat", "hard bass"]}


def suggest(review: dict, items: list[dict]) -> dict:
    """Tudo que a tela mostra. Vazio se não é Short ou não tem cortes nem golpes para medir."""
    if review.get("aspect") != "9:16":
        return {}
    points, seconds, drop = moments(items)
    found = fit(points)
    if not found:
        return {}
    return {**found, **mood(review), "drop": round(drop, 1) if drop is not None else None, "segundos": round(seconds, 1)}
