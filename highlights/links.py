"""Ligar cada Short ao vídeo completo (#54): quem gosta do Short precisa de um caminho até a luta inteira.

O campo é o "Vídeo relacionado" do YouTube Studio. A API do YouTube não tem esse campo (conferido na descrição oficial
dela em 16/12/2026), então o Pajau acha o vídeo certo, abre o Short no Studio e lembra até a pessoa marcar que ligou.
O par fica em "ligacao", junto do que foi enviado ao YouTube: {"longo": id, "nenhum" ou "", "feito": quando}."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from . import youtube
from .ai.who import _key
from .realtime import real_now

NONE = "nenhum"
SAME = 3.0  # segundos em comum da gravação para ser a mesma luta


def _aired(sent: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(sent["agendado"]).astimezone() if sent.get("agendado") else None
    except ValueError:
        return None


def entry(folder: Path, review: dict, items: list[dict], game: str, channel: str) -> dict:
    """O que interessa de um corte publicado."""
    sent = youtube.sent(folder) or {}
    live = folder.parent.parent if folder.parent.name == "cortes" else folder
    when = _aired(sent)
    public = sent.get("visibilidade") in ("publico", "ja", "nao_listado", None)
    return {"pasta": folder, "id": sent.get("id", ""), "titulo": sent.get("titulo", ""), "studio": sent.get("studio", ""),
            "ligacao": sent.get("ligacao") or {}, "short": review.get("aspect") == "9:16", "live": live, "jogo": _key(game),
            "canal": channel, "trechos": [(float(i["start"]), float(i["end"])) for i in items],
            "quando": when or datetime.fromtimestamp((folder / "resultado.json").stat().st_mtime).astimezone(),
            # O Studio só deixa escolher vídeo público ou não listado: agendado ainda está privado.
            "no_ar": public and (when is None or when <= real_now()), "privado": not public}


def _shared(a: dict, b: dict) -> float:
    return sum(max(0.0, min(e1, e2) - max(s1, s2)) for s1, e1 in a["trechos"] for s2, e2 in b["trechos"])


def options(short: dict, everyone: list[dict]) -> list[dict]:
    """Os vídeos longos que servem para este Short, o melhor primeiro, com o motivo: a mesma luta, a mesma live (o mais
    perto), e depois os do mesmo jogo, do mais novo ao mais velho. Outro jogo ou outro canal nunca."""
    found = []
    for long in everyone:
        if long["short"] or long["canal"] != short["canal"] or long["privado"]:
            continue
        shared = _shared(short, long) if long["live"] == short["live"] else 0.0
        if shared >= SAME:
            rank, why = 0, "tem a mesma luta"
        elif long["live"] == short["live"]:
            rank, why = 1, "é da mesma live"
        elif short["jogo"] and long["jogo"] == short["jogo"]:
            rank, why = 2, "é o mais novo do mesmo jogo"
        else:
            continue
        found.append((rank, -shared, -long["quando"].timestamp(), {**long, "motivo": why}))
    found.sort(key=lambda f: f[:3])
    result = [f[3] for f in found]
    for later in result[1:]:
        if later["motivo"].startswith("é o mais novo"):
            later["motivo"] = "é do mesmo jogo"
    if result and all(r["motivo"] == "é do mesmo jogo" or r is result[0] for r in result):  # entre iguais, o que já está no ar
        ready = next((r for r in result if r["no_ar"]), None)
        if ready and result[0]["motivo"].startswith("é o mais novo") and not result[0]["no_ar"]:
            result.remove(ready)
            result.insert(0, ready)
    return result


def status(short: dict, everyone: list[dict]) -> dict:
    """A situação deste Short: {"estado", "longo", "opcoes"}. estado: "ligado", "dispensado", "sem_longo" (ainda não há
    vídeo longo), "esperando" (o longo ainda vai estrear) ou "falta"."""
    saved, found = short["ligacao"], options(short, everyone)
    chosen = next((o for o in found if o["id"] == saved.get("longo")), None) or (
        found[0] if found and not saved.get("feito") else None)  # ligado a um vídeo que sumiu daqui: não mostra outro título
    if saved.get("feito"):
        state = "ligado"
    elif saved.get("longo") == NONE:
        state = "dispensado"
    elif not chosen:
        state = "sem_longo"
    else:
        state = "falta" if chosen["no_ar"] else "esperando"
    return {"estado": state, "longo": chosen, "opcoes": found, "studio": short["studio"]}


def choose(folder: Path, long_id: str, done: bool) -> None:
    """Guarda a escolha. Sem vídeo para ligar, não existe "já liguei"."""
    done = done and long_id not in ("", NONE)
    youtube.record(folder, ligacao={"longo": long_id, "feito": real_now().isoformat(timespec="seconds") if done else ""})


def linked(everyone: list[dict]) -> dict[str, list[str]]:
    """{id do longo: [quando cada Short foi ligado a ele]}."""
    found: dict[str, list[str]] = {}
    for short in everyone:
        if short["short"] and short["ligacao"].get("feito"):
            found.setdefault(short["ligacao"]["longo"], []).append(short["ligacao"]["feito"])
    return found
