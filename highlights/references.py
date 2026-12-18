"""Canais que inspiram (#56): o que saiu da curva no nicho, para a IA usar a ideia sem copiar.

Lê o que é público (títulos, views e duração dos 30 últimos vídeos e Shorts) de até 5 canais, uma vez por dia e só ao
fazer um vídeo. Cada vídeo é comparado só com o próprio canal: fora da curva é 3 vezes a mediana dele ou mais, então
canal grande não ganha sempre. Fica em data/referencias.json, no seu PC.
"""
from __future__ import annotations

import json
import re
import time
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

from .channel import DAY, channel_url

FILE = Path("data") / "referencias.json"
MOST = 5
OUTLIER = 3.0
MIN_POSTS = 5  # com menos, a mediana não quer dizer nada
SIMILAR = 0.8


def handles(text: str) -> list[str]:
    """Os canais escritos pela pessoa (separados por vírgula, espaço ou linha), só os que são endereço de canal."""
    found = [channel_url(part) for part in re.split(r"[\s,;]+", text or "") if part]
    return list(dict.fromkeys(u for u in found if u))[:MOST]


def _load() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def refresh(urls: list[str], reader=None, stats=None) -> dict:
    """Lê de novo os canais com mais de um dia. Canal fora do ar ou sem internet: fica o que já havia, sem travar nada.
    `stats(ids)`: views e duração pela API do YouTube, para os Shorts (a leitura sem login não traz as views deles)."""
    from .channel import read_channel
    reader = reader or read_channel
    data, changed = _load(), False
    for url in urls:
        if time.time() - (data.get(url) or {}).get("lido_em", 0) < DAY:
            continue
        try:
            read = reader(url)
        except Exception:
            continue
        shorts = read.get("shorts", [])
        if stats and shorts and not any(p.get("views") for p in shorts):
            try:
                numbers = stats([p["id"] for p in shorts if p.get("id")])
                shorts = [{**p, **numbers.get(p.get("id"), {})} for p in shorts]
            except Exception:
                pass
        read = {**read, "shorts": shorts}
        data[url] = {"nome": read.get("nome") or url.rsplit("/", 1)[-1], "arroba": read.get("arroba", ""),
                     "shorts": read.get("shorts", []), "videos": read.get("videos", []), "lido_em": time.time()}
        changed = True
    if changed:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        FILE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return {u: data[u] for u in urls if u in data}


def _median(values: list[int]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


def _shape(title: str) -> str:
    """A estrutura do título, para achar série: sem números, sem acento, as 3 primeiras palavras."""
    plain = unicodedata.normalize("NFD", title.lower())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    words = re.sub(r"\d+", "#", plain).replace("|", " ").replace(":", " ").split()
    return " ".join(words[:3])


def outliers(read: dict[str, dict], aspect: str) -> list[dict]:
    """Os fora da curva de cada canal neste formato, do mais acima da mediana para baixo."""
    tab = "shorts" if aspect == "9:16" else "videos"
    found = []
    for url, channel in read.items():
        posts = [p for p in channel.get(tab) or [] if p.get("views")]
        if len(posts) < MIN_POSTS:
            continue
        middle = max(1.0, _median([p["views"] for p in posts]))
        series: dict[str, int] = {}
        for p in posts:
            series[_shape(p["titulo"])] = series.get(_shape(p["titulo"]), 0) + 1
        for p in posts:
            if p["views"] >= OUTLIER * middle:
                found.append({**p, "canal": channel.get("arroba") or channel["nome"], "url_canal": url,
                              "vezes": round(p["views"] / middle, 1), "mediana": round(middle),
                              "serie": series[_shape(p["titulo"])] >= 3})
    return sorted(found, key=lambda p: -p["vezes"])


def medians(read: dict[str, dict]) -> list[str]:
    """"@canal: Shorts 1.200 views, vídeos 8.000" (a mediana de cada um), para a tela."""
    found = []
    for channel in read.values():
        seen = lambda tab: [p["views"] for p in channel.get(tab) or [] if p.get("views")]
        parts = [f"{name} {round(_median(seen(tab))):,}".replace(",", ".")
                 for tab, name in (("shorts", "Shorts"), ("videos", "vídeos")) if len(seen(tab)) >= MIN_POSTS]
        if parts:
            found.append(f"{channel.get('arroba') or channel['nome']}: mediana de {' e '.join(parts)} views")
    return found


def prompt(read: dict[str, dict], aspect: str) -> str:
    """Resumo curto para a IA (umas 400 palavras no máximo). Vazio se não há nada fora da curva."""
    best = outliers(read, aspect)[:8]
    if not best:
        return ""
    name = "Shorts" if aspect == "9:16" else "vídeos"
    lines = [f"Canais que inspiram o criador: {name} que saíram da curva no nicho (cada um comparado só com o próprio canal):"]
    for p in best:
        extra = (f", {p['segundos']} s" if p.get("segundos") else "") + (", faz parte de uma série" if p["serie"] else "")
        lines.append(f"- \"{p['titulo']}\" ({p['canal']}: {p['vezes']:g} vezes a mediana{extra})")
    seconds = sorted(p["segundos"] for p in best if p.get("segundos"))
    if len(seconds) >= 3:
        lines.append(f"- Duração dos que pegaram: de {seconds[0]} a {seconds[-1]} s, metade até {seconds[len(seconds) // 2]} s.")
    lines.append("- Use o TIPO de ideia que funcionou (o momento, a promessa, o formato). Nunca copie título, capa, bordão ou "
                 "marca de outro canal: o título é deste vídeo e deste criador.")
    return "\n".join(lines)


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    return " ".join("".join(c for c in text if not unicodedata.combining(c) and (c.isalnum() or c.isspace())).split())


def too_close(title: str, read: dict[str, dict]) -> str:
    """O título de outro canal muito parecido com este, ou "". """
    mine = _plain(title)
    for channel in read.values():
        for p in (channel.get("shorts") or []) + (channel.get("videos") or []):
            if SequenceMatcher(None, mine, _plain(p["titulo"])).ratio() >= SIMILAR:
                return p["titulo"]
    return ""
