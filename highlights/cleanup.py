"""Liberar espaço: apaga só o que dá para refazer ou que já cumpriu o papel. A gravação original nunca é tocada.

- cache/: refeito quando precisar.
- Vídeo pronto já publicado. Short: só depois de ir também para o TikTok (pelo Pajau ou marcado 'já postei').
- Versão antiga de um vídeo gerado de novo (a tela usa só a última).
Trechos, capas e números do canal ficam: são pequenos e a tela Aprendizado usa.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from . import tiktok, youtube

CACHE = Path("cache")


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def _done(folder: Path, result: dict) -> bool:
    if not youtube.sent(folder):
        return False
    try:
        short = json.loads((folder / "revisao.json").read_text(encoding="utf-8")).get("aspect") == "9:16"
    except (OSError, ValueError):
        short = True  # na dúvida, trata como Short: só apaga se o TikTok também já recebeu
    # Short: muita gente posta no TikTok à mão, baixando daqui. Só sai quando foi para lá (pelo Pajau ou marcado na tela Vídeos).
    return not short or bool(tiktok.sent(folder) or (result.get("youtube") or {}).get("tiktok_manual"))


def plan(output: Path) -> dict:
    """O que sairia: {"cache": bytes, "videos": [arquivos], "total": bytes}."""
    videos = []
    for folder in sorted({p.parent for p in output.glob("*/cortes/*/video-final-*.mp4")} |
                         {p.parent for p in output.glob("*/video-final-*.mp4")}):
        result = youtube.read_result(folder)
        current = re.split(r"[\\/]", result.get("video") or "")[-1]  # vale para caminho do Windows e do Linux
        clean = re.split(r"[\\/]", (result.get("musica") or {}).get("sem_musica") or "")[-1]  # para refazer com outra faixa
        for video in sorted(folder.glob("video-final-*.mp4")):
            if video.name not in (current, clean) or _done(folder, result):
                videos.append(video)
    cache = _size(CACHE) if CACHE.exists() else 0
    return {"cache": cache, "videos": videos, "total": cache + sum(v.stat().st_size for v in videos)}


def run(output: Path) -> int:
    """Apaga e devolve quantos bytes liberou."""
    found = plan(output)
    for video in found["videos"]:
        video.unlink(missing_ok=True)
    if CACHE.exists():
        shutil.rmtree(CACHE, ignore_errors=True)
    return found["total"]


def gigas(size: int) -> str:
    return f"{size / 1e9:.1f} GB".replace(".", ",") if size >= 1e8 else f"{size / 1e6:.0f} MB"
