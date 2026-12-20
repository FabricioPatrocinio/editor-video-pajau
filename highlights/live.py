"""Título, descrição e capa da live, prontos antes de ela começar.

O pacote fica guardado em data/live.json. Antes de o OBS começar, `start` cria a transmissão no canal já com título,
descrição e capa, ligada na chave do OBS e com início automático: sem abrir o YouTube Studio. Se a live já existe
(aberta pelo Studio), `apply` acha ela no canal e troca título, descrição e capa de uma vez.
Cada pacote vale para uma live só: depois de aplicado, fica marcado com o id dela e não é aplicado de novo.
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from . import youtube

FILE = Path("data") / "live.json"


def load() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(data: dict) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def channel(given: str = "") -> str:
    """O canal do Pajau da live: o pedido, senão o último usado que tem YouTube, senão o primeiro com YouTube."""
    from .channel import channels, last_used
    if given:
        return given
    linked = [c["id"] for c in channels() if youtube.options(c["id"])["conta"]]
    return last_used() if last_used() in linked else (linked[0] if linked else "")


def prepare(title: str, description: str, cover: str | Path | None, channel: str, playlist: str = "") -> dict:
    """Guarda o pacote da próxima live (troca o anterior, mesmo se ele ainda não foi usado).
    `playlist`: o nome da playlist da série; a live entra nela sozinha (e a playlist é criada se não existir)."""
    if not title.strip():
        raise RuntimeError("Falta o título da live.")
    if cover and not Path(cover).is_file():
        raise RuntimeError(f"A capa não existe: {cover}")
    data = {"titulo": youtube.clean_text(title, 100), "descricao": youtube.clean_text(description, 5000),
            "capa": str(Path(cover).resolve()) if cover else "", "canal": channel, "playlist": playlist.strip(),
            "preparado": datetime.now().isoformat(timespec="minutes"), "aplicado": None}
    _write(data)
    return data


def _into_playlist(package: dict, video_id: str, channel: str, client) -> str:
    """Põe a live na playlist da série. Se falhar, a live continua certa: só devolve o motivo."""
    if not package.get("playlist"):
        return ""
    try:
        youtube.add_to_playlist(video_id, package["playlist"], channel, client)
        return "ok"
    except Exception as error:  # a live já está pronta; a playlist é um extra
        return str(error) or "falhou"


def pending() -> dict | None:
    data = load()
    return data if data.get("titulo") and not data.get("aplicado") else None


def apply(wait: float = 180, pause: float = 10, client=None, sleep=time.sleep) -> str:
    """Põe o pacote na live que está no ar. Espera até `wait` segundos ela aparecer. Devolve o que aconteceu.
    `client` (testes): uma função que devolve um httpx.Client novo; cada chamada ao YouTube fecha o seu."""
    package = pending()
    if not package:
        return "Nenhum pacote de live esperando."
    channel = package.get("canal", "")
    http = client or (lambda: None)
    deadline = time.monotonic() + wait
    while True:
        found = youtube.current_live(channel, http())
        if found or time.monotonic() >= deadline:
            break
        sleep(pause)
    if not found:
        return "Não achei a live no YouTube. Ela começou? O pacote continua guardado: rode de novo quando estiver no ar."
    youtube.update_video(found["id"], package["titulo"], package["descricao"], channel, http())
    notice = youtube.set_thumbnail(found["id"], Path(package["capa"]), channel, http()) if package.get("capa") else ""
    listed = _into_playlist(package, found["id"], channel, http())
    package["aplicado"] = {"id": found["id"], "quando": datetime.now().isoformat(timespec="minutes"), "capa": notice or "ok",
                           "playlist": listed}
    _write(package)
    return f"Live https://youtu.be/{found['id']} com título, descrição e capa." + (f" Capa: {notice}" if notice else "") + \
        (f" Playlist: {listed}" if listed else "")


def start(client=None) -> str:
    """Antes de o OBS começar: garante uma transmissão no canal para o sinal entrar, com o pacote guardado.
    Já existe uma agendada? Usa ela. Já está no ar? Só aplica o pacote. Sem pacote novo, repete o título da última."""
    package = pending()
    last = package or load()
    if not last.get("titulo"):
        raise RuntimeError("Não há pacote de live: guarde um com título antes de começar.")
    channel = last.get("canal", "")
    http = client or (lambda: None)
    found = youtube.current_live(channel, http())
    if found and not package:
        return f"Live pronta: https://youtu.be/{found['id']} (sem pacote novo, ficou o título que ela já tinha)."
    if found:
        youtube.update_video(found["id"], package["titulo"], package["descricao"], channel, http())
        broadcast = found["id"]
    else:
        broadcast = youtube.create_live(last["titulo"], last.get("descricao", ""), channel, http())
    notice = ""
    if package:
        notice = youtube.set_thumbnail(broadcast, Path(package["capa"]), channel, http()) if package.get("capa") else ""
        listed = _into_playlist(package, broadcast, channel, http())
        package["aplicado"] = {"id": broadcast, "quando": datetime.now().isoformat(timespec="minutes"), "capa": notice or "ok",
                               "playlist": listed}
        _write(package)
        notice += f" Playlist: {listed}" if listed else ""
    elif last.get("capa") and Path(last["capa"]).is_file():
        notice = youtube.set_thumbnail(broadcast, Path(last["capa"]), channel, http())
    return f"Live criada no canal: https://youtu.be/{broadcast} — entra no ar sozinha quando o OBS começar." + \
        (f" Capa: {notice}" if notice else "")
