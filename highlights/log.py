"""Registro local de erros e avisos, para achar falhas depois (data/logs/erros.jsonl, uma linha JSON por problema).

Fica só no PC, fora do Git. Nunca guarda chaves: tokens e segredos são apagados do texto antes de gravar.
Escrever o registro nunca pode quebrar o Pajau: qualquer falha aqui é ignorada.
"""
from __future__ import annotations

import json
import platform
import re
import threading
import traceback
from datetime import datetime
from pathlib import Path

FOLDER = Path("data") / "logs"
LIMIT = 2_000_000  # passou de ~2 MB: vira erros-antigo.jsonl e começa outro
_LOCK = threading.Lock()
_SECRET = re.compile(r"(Bearer\s+|(?:access_token|refresh_token|client_secret|code_verifier|key|token|segredo)[\"']?\s*[:=]\s*[\"']?)"
                     r"[\w.\-~/+=]{6,}", re.I)


def _hide(text: str) -> str:
    return _SECRET.sub(lambda m: m.group(1) + "***", text)


def problem(where: str, error: BaseException | str, level: str = "erro", **info) -> None:
    """Anota um problema. `where`: a parte do Pajau (ex.: "youtube.publicar"); `info`: pasta, corte, o que ajudar."""
    try:
        from . import __version__
        entry = {"quando": datetime.now().astimezone().isoformat(timespec="seconds"), "nivel": level, "onde": where,
                 "mensagem": _hide(str(error) or error.__class__.__name__), "versao": __version__,
                 "sistema": platform.system()}
        if isinstance(error, BaseException):
            entry["tipo"] = error.__class__.__name__
            entry["detalhe"] = _hide("".join(traceback.format_exception(error))[-3000:])
        entry.update({k: _hide(str(v)) for k, v in info.items()})
        with _LOCK:
            FOLDER.mkdir(parents=True, exist_ok=True)
            path = FOLDER / "erros.jsonl"
            if path.exists() and path.stat().st_size > LIMIT:
                path.replace(FOLDER / "erros-antigo.jsonl")
            with path.open("a", encoding="utf-8") as file:
                file.write(json.dumps(entry, ensure_ascii=False) + "\n")
        if level == "erro":  # a janela do terminal também conta: sem isso, o erro parece não ter existido
            print(f"[erro] {where}: {entry['mensagem']} (detalhe em data/logs/erros.jsonl)", flush=True)
    except Exception:
        pass


def warnings(where: str, notes: list[str], **info) -> None:
    """Os avisos com ⚠️ que a tela mostrou (barra de vida não achada, IA que falhou…): os gaps a revisar."""
    for note in notes or []:
        if str(note).startswith("⚠️"):
            problem(where, str(note), "aviso", **info)


def read(limit: int = 200) -> list[dict]:
    """Os últimos registros, do mais novo para o mais velho."""
    lines = []
    for name in ("erros-antigo.jsonl", "erros.jsonl"):
        try:
            lines += (FOLDER / name).read_text(encoding="utf-8").splitlines()
        except OSError:
            pass
    found = []
    for line in reversed(lines[-limit:]):
        try:
            found.append(json.loads(line))
        except ValueError:
            pass
    return found
