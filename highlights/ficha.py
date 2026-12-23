"""Ficha de cada vídeo gerado (#65): com que versão do editor e com quais opções ele saiu.

Sem isso o Aprendizado não separa o efeito de uma mudança no editor do efeito do chefe, do horário ou da sorte: em
20/12/2026 mudaram juntos abertura, final, câmera, zoom, legenda e capa, e não dava para dizer o que ajudou.
A ficha fica em `ficha.json` na pasta do corte e não é tocada ao publicar. Corte sem ficha conta como versão
"desconhecida": nunca se deduz pela data, porque o PC pode ter rodado um código mais velho.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
UNKNOWN = "desconhecida"
_CODE: str | None = None


def code_mark() -> str:
    """Uma marca do código que está rodando: o mesmo código dá a mesma marca, com ou sem git (a instalação por
    atualizar.bat não tem .git)."""
    global _CODE
    if _CODE is None:
        digest = hashlib.sha1()
        for path in sorted(ROOT.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            digest.update(path.relative_to(ROOT).as_posix().encode())
            digest.update(path.read_bytes().replace(b"\r\n", b"\n"))  # CRLF do zip e LF do git: mesmo código
        _CODE = digest.hexdigest()[:10]
    return _CODE


def commit() -> str:
    """O commit do git, quando a pasta é um clone; senão vazio."""
    try:
        done = subprocess.run(["git", "-C", str(ROOT.parent), "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, timeout=5)
        return done.stdout.strip() if done.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def build(review: dict, items: list[dict], shorts: dict | None, covers: dict | None, fade_out: float) -> dict:
    """As opções que valeram de fato neste vídeo."""
    aspect = review.get("aspect", "16:9")
    seconds = sum(float(i["end"]) - float(i["start"]) for i in items)
    ficha = {"versao": code_mark(), "commit": commit(), "feita": datetime.now().isoformat(timespec="seconds"),
             "formato": aspect, "duracao": round(seconds, 1), "trechos": len(items),
             "modo": "estilo" if review.get("estilo") else "tutorial" if review.get("tutorial") else "história",
             "gancho": bool(review.get("hook")) if aspect == "9:16" else False, "fade_final": fade_out,
             "abre_com_previa": bool(items and items[0].get("kind") == "amostra"),
             "abre_com_cutscene": bool(items and items[0].get("cinematic"))}
    if aspect == "9:16" and shorts:
        ficha["short"] = {k: shorts[k] for k in ("layout", "zoom", "follow", "smart", "subtitles", "punch",
                                                  "camera_height") if k in shorts}
    try:
        cover = covers["covers"][int(covers.get("selected", 1)) - 1]
        ficha["capa"] = {"texto": str(cover.get("text", "")).replace("*", ""), "cor": cover.get("shown") or cover.get("color"),
                         "fonte": cover.get("font")}
    except (TypeError, KeyError, IndexError, ValueError):
        pass
    return ficha


def save(folder: Path, ficha: dict) -> None:
    (folder / "ficha.json").write_text(json.dumps(ficha, ensure_ascii=False, indent=1), encoding="utf-8")


def load(folder: Path) -> dict:
    """A ficha do corte; sem ela (cortes de antes de 23/12/2026), versão desconhecida."""
    try:
        return json.loads((folder / "ficha.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"versao": UNKNOWN}
