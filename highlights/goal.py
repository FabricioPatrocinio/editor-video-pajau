"""Meta de monetização (#59): inscritos, horas de vídeo longo e live, e views de Short, perto das regras do YouTube.

As regras ficam em monetizacao.json, com data de início e fim: em 01/02/2027 a etapa de anúncios troca sozinha. Os
números são estimativa: a API não desconta tudo que o YouTube desconta (vídeo apagado, privado ou de anúncio). O oficial
fica no YouTube Studio, aba Ganhar.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

from . import youtube
from .learn import ANALYTICS, _rows

RULES = Path(__file__).with_name("monetizacao.json")
COUNTED = ("videoondemand", "livestream")  # horas de Short não contam para a meta
PACE_DAYS = 28


def stages(today: date | None = None) -> list[dict]:
    """As etapas que valem hoje, na ordem."""
    day = (today or date.today()).isoformat()
    data = json.loads(RULES.read_text(encoding="utf-8"))
    return [s for s in data["etapas"] if s["desde"] <= day <= s.get("ate", "9999")]


def _format(row: dict) -> str:
    """O formato da linha. O YouTube já escreveu dos dois jeitos: "videoOnDemand" e "VIDEO_ON_DEMAND"."""
    return str(row.get("creatorContentType") or "").replace("_", "").lower()


def _hours(rows: list[dict]) -> float:
    return sum(float(r.get("estimatedMinutesWatched") or 0) for r in rows if _format(r) in COUNTED) / 60


def fetch(channel: str, client: httpx.Client | None = None, today: date | None = None) -> dict:
    """Os números de hoje e das últimas 4 semanas. Cada parte que falha fica vazia, com o motivo, sem esconder as outras."""
    today = today or date.today()
    found: dict = {"lido_em": datetime.now().timestamp(), "erros": []}
    with client or httpx.Client(timeout=30) as http:
        def report(days: int, metrics: str, **extra) -> list[dict]:
            return _rows(youtube._send(http, channel, "GET", ANALYTICS, params={
                "ids": "channel==MINE", "startDate": (today - timedelta(days=days - 1)).isoformat(),
                "endDate": today.isoformat(), "metrics": metrics, **extra}))
        answer = youtube._send(http, channel, "GET", f"{youtube.API}/channels", params={"part": "statistics,snippet", "mine": "true"})
        if answer.status_code == 200 and answer.json().get("items"):
            item = answer.json()["items"][0]
            found["inscritos"] = int(item["statistics"].get("subscriberCount") or 0)
            found["desde"] = item["snippet"].get("publishedAt", "")[:10]
        else:
            found["erros"].append("inscritos")
        for key, days, metrics in (("horas", 365, "estimatedMinutesWatched"), ("horas_28", PACE_DAYS, "estimatedMinutesWatched"),
                                   ("shorts", 90, "engagedViews"), ("shorts_28", PACE_DAYS, "engagedViews")):
            try:
                rows = report(days, metrics, dimensions="creatorContentType")
            except RuntimeError as error:
                found["erros"].append(str(error))
                continue
            found[key] = round(_hours(rows), 1) if metrics.startswith("estimated") else \
                sum(int(r.get("engagedViews") or 0) for r in rows if _format(r) == "shorts")
        try:
            row = (report(PACE_DAYS, "subscribersGained,subscribersLost") or [{}])[0]
            found["inscritos_28"] = int(row.get("subscribersGained") or 0) - int(row.get("subscribersLost") or 0)
        except RuntimeError as error:
            found["erros"].append(str(error))
    found["erros"] = list(dict.fromkeys(found["erros"]))
    return found


def _window(per_day: float, days: int, target: float, unit: str) -> str:
    """Horas e views de Short contam numa janela que anda (12 meses, 90 dias): o que entra sai depois. Então a pergunta é
    onde a janela fecha se o ritmo continuar, não quando a soma chega."""
    total = per_day * days
    shown = f"{total:,.0f}".replace(",", ".")
    return (f"no ritmo das últimas 4 semanas, a janela fecha com uns {shown} {unit}"
            + (": passa" if total >= target else
               f"; para chegar, precisa de uns {f'{target / days:,.0f}'.replace(',', '.')} {unit} por dia"))


def _when(missing: float, per_day: float, today: date) -> str:
    if missing <= 0:
        return ""
    if per_day <= 0:
        return "nesse ritmo, não chega"
    days = missing / per_day
    return "nesse ritmo, mais de 3 anos" if days > 3 * 365 else f"nesse ritmo, perto de {(today + timedelta(days=days)):%m/%Y}"


def progress(numbers: dict, today: date | None = None) -> dict:
    """A próxima etapa ainda não alcançada e quanto falta em cada número, com o ritmo das últimas 4 semanas (só se o
    canal tem 4 semanas ou mais)."""
    today = today or date.today()
    born = numbers.get("desde") or ""
    paced = bool(born) and date.fromisoformat(born) <= today - timedelta(days=PACE_DAYS)
    subs, hours, shorts = (numbers.get(k) for k in ("inscritos", "horas", "shorts"))
    done = lambda s: (subs or 0) >= s["inscritos"] and ((hours or 0) >= s["horas"] or (shorts or 0) >= s["shorts"])
    stage = next((s for s in stages(today) if not done(s)), None)
    if not stage:
        return {"etapa": None}
    rows = []
    for key, label, value, target, pace in (("inscritos", "Inscritos", subs, stage["inscritos"], numbers.get("inscritos_28")),
                                            ("horas", "Horas de vídeo longo e live (12 meses)", hours, stage["horas"], numbers.get("horas_28")),
                                            ("shorts", "Views de Short (90 dias)", shorts, stage["shorts"], numbers.get("shorts_28"))):
        if value is None:
            rows.append({"chave": key, "nome": label, "valor": None, "meta": target})
            continue
        when = ""
        if paced and pace is not None and value < target:
            when = _when(target - value, pace / PACE_DAYS, today) if key == "inscritos" else \
                _window(pace / PACE_DAYS, 365 if key == "horas" else 90, target, "h" if key == "horas" else "views")
        rows.append({"chave": key, "nome": label, "valor": value, "meta": target, "falta": max(0, target - value),
                     "parte": round(min(1.0, value / target), 3), "quando": when})
    return {"etapa": stage, "linhas": rows, "ritmo": paced}


def closer(videos: list[dict], limit: int = 3) -> dict:
    """Dos vídeos do Pajau: os que mais trouxeram horas (vídeo longo; Short não conta) e os que mais trouxeram inscritos."""
    hours = lambda v: float((v["analise"].get("totais") or {}).get("estimatedMinutesWatched") or 0) / 60
    subs = lambda v: int((v["analise"].get("totais") or {}).get("subscribersGained") or 0)
    pick = lambda items, key: [{"titulo": v["titulo"], "url": v.get("url", ""), "short": v["short"], "valor": round(key(v), 1)}
                               for v in sorted(items, key=key, reverse=True)[:limit] if key(v) > 0]
    return {"horas": pick([v for v in videos if not v["short"]], hours), "inscritos": pick(videos, subs)}


def context(goal: dict | None) -> str:
    """Uma linha para a IA: o que mais aproximou da meta. Vazio sem números."""
    if not goal or not goal.get("perto"):
        return ""
    near = goal["perto"]
    parts = []
    if near["horas"]:
        parts.append(f"mais horas assistidas: \"{near['horas'][0]['titulo']}\"")
    if near["inscritos"]:
        parts.append(f"mais inscritos: \"{near['inscritos'][0]['titulo']}\" ({'Short' if near['inscritos'][0]['short'] else 'vídeo longo'})")
    return ("- Meta do canal é monetizar (inscritos e horas de vídeo longo e live; horas de Short não contam). Trouxeram "
            + " e ".join(parts) + ". Pese isso nas ideias; o pedido vence.") if parts else ""
