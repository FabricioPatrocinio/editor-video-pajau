"""Os pedidos que a pessoa já escreveu, palavra por palavra, para usar de novo com um clique.

São guardados quando ela clica em Analisar, antes de qualquer coisa poder falhar. Ficam em data/pedidos.json, no PC dela.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

REQUESTS_FILE = Path("data") / "pedidos.json"
FIELDS = ("pedido", "ignorar", "jogo", "pular", "formato", "duracao", "quantidade", "inteiro", "modo_estilo", "caminho")
KEEP, SHOW = 60, 12


def _load() -> list[dict]:
    try:
        data = json.loads(REQUESTS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [r for r in data if isinstance(r, dict) and r.get("pedido")] if isinstance(data, list) else []


def _key(request: dict) -> str:
    return " ".join(str(request.get("pedido", "")).lower().split())


def save_request(form) -> None:
    """Guarda o que está na tela. O mesmo texto de novo só sobe para o topo da lista."""
    entry = {name: str(form.get(name) or "") for name in FIELDS}
    if not entry["pedido"].strip():
        return
    entry["quando"] = datetime.now().isoformat(timespec="minutes")
    others = [r for r in _load() if _key(r) != _key(entry)]
    REQUESTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    REQUESTS_FILE.write_text(json.dumps([entry, *others][:KEEP], ensure_ascii=False, indent=1), encoding="utf-8")


def past_requests(output: Path) -> list[dict]:
    """Os mais novos primeiro, incluindo os de vídeos feitos antes de esta lista existir."""
    found = _load()
    for path in output.glob("*/cortes/*/pedido.json"):
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if old.get("pedido") and not old.get("lote"):  # nos lotes o texto ganhou "· Short 1"
            duration = f"{float(old.get('duracao') or 0):g}"
            found.append({"pedido": old["pedido"], "jogo": old.get("jogo", ""), "formato": old.get("aspect", ""),
                          "duracao": "" if duration == "0" else duration, "quando": old.get("quando", "")})
    unique: dict[str, dict] = {}
    for request in sorted(found, key=lambda r: r.get("quando", ""), reverse=True):
        unique.setdefault(_key(request), request)
    result = []
    for request in list(unique.values())[:SHOW]:
        try:
            when = datetime.fromisoformat(request["quando"]).strftime("%d/%m %H:%M")
        except (KeyError, ValueError):
            when = ""
        result.append({**{name: "" for name in FIELDS}, **request, "data": when})
    return result
