"""Os seus canais: do que cada um é e o que já foi publicado, para títulos e descrições combinarem com ele.

Com o @, lê só o que é público no YouTube (nome, descrição, títulos e views), sem login e sem chave. Sem o @, vale só o
que você disser dele. Fica em data/canais.json, no seu PC (fora do Git), e se atualiza uma vez por dia, ao fazer um vídeo.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import language

CHANNELS_FILE = Path("data") / "canais.json"
DAY = 24 * 3600
EMPTY = {"id": "", "endereco": "", "sobre": "", "idioma": "pt", "inspira": "", "nome": "", "arroba": "", "inscritos": 0, "shorts": [], "videos": [], "lido_em": 0}


def channel_url(text: str) -> str:
    """Aceita @nome ou qualquer link do canal (até o do Studio). "" se não for: um nome solto não é um endereço."""
    text = unquote((text or "").strip())
    handle = r"@[\w.\-·]{3,30}"
    if re.fullmatch(handle, text):
        return f"https://www.youtube.com/{text}"
    link = urlparse(text if "://" in text else f"https://{text}")
    if link.hostname not in ("youtube.com", "www.youtube.com", "m.youtube.com", "studio.youtube.com"):
        return ""
    found = re.match(rf"/(channel/UC[\w-]{{22}}|{handle}|(?:c|user)/[\w.\-]+)", link.path)
    return f"https://www.youtube.com/{found[1]}" if found else ""


def _load() -> dict:
    try:
        data = json.loads(CHANNELS_FILE.read_text(encoding="utf-8"))
        return {"canais": [{**EMPTY, **c} for c in data["canais"]], "ultimo": str(data.get("ultimo") or "")}
    except (OSError, ValueError, KeyError, TypeError):
        return {"canais": [], "ultimo": ""}


def _write(data: dict) -> None:
    CHANNELS_FILE.parent.mkdir(parents=True, exist_ok=True)
    CHANNELS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def channels() -> list[dict]:
    return _load()["canais"]


def get_channel(key: str) -> dict:
    """O canal escolhido, ou um vazio (nenhum, ou já removido)."""
    return next((c for c in channels() if key and c["id"] == key), dict(EMPTY))


def last_used() -> str:
    return get_channel(_load()["ultimo"])["id"]


def remember(key: str) -> None:
    """O próximo vídeo já abre com este canal marcado ("" = nenhum)."""
    data = _load()
    if data["canais"]:
        _write({**data, "ultimo": key})


def set_language(key: str, choice: str) -> None:
    """O idioma do que este canal publica (language.py)."""
    data = _load()
    _write({**data, "canais": [{**c, "idioma": choice} if c["id"] == key else c for c in data["canais"]]})


def remove_channel(key: str) -> None:
    data = _load()
    _write({"canais": [c for c in data["canais"] if c["id"] != key],
            "ultimo": "" if data["ultimo"] == key else data["ultimo"]})


def _tab(url: str, tab: str) -> dict:
    import yt_dlp
    options = {"quiet": True, "no_warnings": True, "skip_download": True, "extract_flat": "in_playlist",
               "playlistend": 30, "socket_timeout": 10, "retries": 1, "logger": _Silent()}
    with yt_dlp.YoutubeDL(options) as reader:
        return reader.extract_info(f"{url}/{tab}", download=False) or {}


class _Silent:
    def debug(self, message): pass
    warning = error = debug


def read_channel(url: str) -> dict:
    """Nome, descrição e os 30 últimos Shorts e vídeos, com as views. Dá erro se o canal não existir."""
    result, failures = {}, []
    for tab in ("shorts", "videos"):
        try:
            page = _tab(url, tab)
        except Exception as error:  # canal sem essa aba: normal
            failures.append(error)
            result[tab] = []
            continue
        result.setdefault("nome", page.get("channel") or page.get("uploader") or "")
        result.setdefault("arroba", page.get("uploader_id") or "")
        result.setdefault("descricao", (page.get("description") or "").strip()[:600])
        result.setdefault("inscritos", int(page.get("channel_follower_count") or 0))
        result[tab] = [{"titulo": str(e["title"])[:120], "views": int(e.get("view_count") or 0), "id": str(e.get("id") or ""),
                        **({"segundos": int(e["duration"])} if e.get("duration") else {})}
                       for e in page.get("entries") or [] if e and e.get("title")]
    if len(failures) == 2:
        missing = any("404" in str(e) or "does not exist" in str(e) for e in failures)
        raise RuntimeError("Não achei esse canal. Confira o @ ou cole o link dele." if missing else
                           "Não consegui ler o canal agora. Confira o @ e a internet e tente de novo.")
    return result


def save_channel(who: str, about: str, key: str = "", inspiring: str | None = None) -> dict:
    """Cadastra ou muda um canal. `who` é o @, o link ou só um nome (canal novo, ou que não está no YouTube)."""
    who, about, old = " ".join((who or "").split()), (about or "").strip()[:800], get_channel(key)
    url = channel_url(who)
    if not who:
        raise RuntimeError("Faltou o @ do canal. Se ele ainda não existe, escreva só um nome.")
    if not url and (who.startswith("@") or "/" in who or re.search(r"youtu\.?be", who)):
        raise RuntimeError("Isso não parece um canal do YouTube. Use o @ (ex.: @seucanal) ou cole o link dele.")
    if not url and not about:
        raise RuntimeError("Sem o @ eu só sei o que você me disser: conte do que é este canal.")
    if url and url == old["endereco"]:  # só mudou o texto: não precisa do YouTube
        channel = {**old, "sobre": about}
    elif url:
        read = read_channel(url)
        description = read.pop("descricao", "")
        channel = {**EMPTY, **read, "endereco": url, "sobre": about or description, "lido_em": time.time()}
        channel["nome"] = channel["nome"] or who
    else:
        channel = {**EMPTY, "nome": who[:60], "sobre": about}
    identity = lambda c: (c["arroba"] or c["endereco"] or c["nome"]).lower()
    data = _load()
    same = [c["id"] for c in data["canais"] if c["id"] == key or identity(c) == identity(channel)]
    before = old if old["id"] else get_channel(same[0] if same else "")
    channel["idioma"] = before["idioma"]
    channel["inspira"] = before["inspira"] if inspiring is None else " ".join(inspiring.split())[:400]
    channel["id"] = old["id"] or (same[0] if same else uuid.uuid4().hex[:8])
    place = next((i for i, c in enumerate(data["canais"]) if c["id"] in same), len(data["canais"]))
    others = [c for c in data["canais"] if c["id"] not in same]
    others.insert(place, channel)
    _write({"canais": others, "ultimo": channel["id"]})
    return channel


def refresh(key: str) -> dict:
    """O canal com os números de hoje (lê de novo se têm mais de um dia). Sem internet, fica com os antigos."""
    from . import youtube
    channel = get_channel(key)
    connected = bool(channel["id"] and youtube.account(key))
    if (channel["endereco"] or connected) and time.time() - channel["lido_em"] > DAY:
        read = {}
        if channel["endereco"]:
            try:
                read = read_channel(channel["endereco"])
            except RuntimeError:
                pass
        if connected:  # com a conta ligada, o próprio YouTube dá likes, comentários e a idade de cada vídeo
            try:
                read["desempenho"] = youtube.channel_stats(key)
            except Exception:
                pass
        if not read:
            return channel
        read.pop("descricao", None)
        channel = {**channel, **read, "lido_em": time.time()}
        data = _load()
        _write({**data, "canais": [channel if c["id"] == key else c for c in data["canais"]]})
    return channel


LIVE = 30 * 60


def _performance(channel: dict, aspect: str) -> list[dict]:
    """Os números da API só do formato pedido. Short: título na aba Shorts ou até 3 minutos."""
    shorts = {p["titulo"] for p in channel.get("shorts") or []}
    is_short = lambda p: p["titulo"] in shorts or 0 < p["segundos"] <= 180
    edited = lambda p: p["segundos"] <= LIVE  # a live inteira é outra coisa: não entra na comparação dos editados
    return [p for p in channel.get("desempenho") or [] if is_short(p) == (aspect == "9:16") and edited(p)]


def channel_prompt(channel: dict, aspect: str) -> str:
    """O canal em poucas linhas, para quem escreve os títulos (uns 500 tokens). "" se nenhum foi escolhido."""
    posts = channel["shorts" if aspect == "9:16" else "videos"]
    if not channel["sobre"] and not posts and not _performance(channel, aspect):
        return ""
    lines = ["Canal do criador (contexto para título, descrição, hashtags, gancho e capa; o pedido vence):"]
    if channel["nome"]:
        lines.append(f"- Nome: {channel['nome']}" + (f" · {channel['inscritos']} inscritos" if channel["inscritos"] else ""))
    if channel["sobre"]:
        lines.append(f"- Do que é: {channel['sobre']}")
    if posts:
        show = lambda items: " | ".join(f"{p['titulo']} ({p['views']} views)" for p in items)
        recent = posts[:10]
        best = [p for p in sorted(posts, key=lambda p: -p["views"])[:5] if p not in recent]
        lines.append(f"- {'Shorts' if aspect == '9:16' else 'Vídeos'} mais recentes: {show(recent)}")
        if best:
            lines.append(f"- Outros com mais views: {show(best)}")
    stats = _performance(channel, aspect)
    if stats:
        show = lambda items: " | ".join(f"{p['titulo']} ({p['por_dia']:g} views/dia em {p['dias']} dias, {p['likes']} likes, "
                                        f"{p['comentarios']} comentários)" for p in items)
        ranked = sorted(stats, key=lambda p: -p["por_dia"])
        lines.append(f"- Dados do próprio canal, mais vistos por dia (justo com vídeo novo): {show(ranked[:5])}")
        if len(ranked) > 2 and ranked[0]["por_dia"] >= 2 * ranked[1]["por_dia"]:
            lines.append(f"- \"{ranked[0]['titulo']}\" foi bem melhor que os outros: use o mesmo tipo de ideia no título "
                         "e na capa, quando este vídeo permitir, sem copiar.")
        if len(ranked) > 7:
            lines.append(f"- Os que menos pegaram: {show(ranked[-3:])}")
    if posts or stats:
        lines.append("- Escreva no tom do canal, para o público dele, sem repetir título já usado. Views são só uma pista "
                     "(poucos vídeos, idades diferentes): aproveite o jeito dos que foram melhor, sem copiar. Esses títulos "
                     "são de OUTROS vídeos: não provam nada sobre este. " +
                     ("Escreva em inglês, mesmo que eles estejam em português." if language.main(channel.get("idioma", "pt")) == "en" else
                      "Escreva em português do Brasil, a não ser que \"Do que é\" peça outro idioma."))
    return "\n".join(lines)
