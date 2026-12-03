"""Quanto da IA já foi usado e quando renova, para a tela.

- Assinatura do Claude: o próprio Claude Code informa (`claude -p /usage`), sem gastar tokens. Vale para a conta toda,
  não só para o Pajau.
- API (Claude ou OpenAI): é pré-paga e uma chave comum não consegue ler o saldo. Então mostra o que o Pajau gastou hoje
  contra o limite que a pessoa pôs no .env, e o link da página onde está o saldo de verdade.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timedelta

from . import usage
from .config import AISettings, load_ai_settings

KEEP_SECONDS = 60
BILLING = {"claude": "https://platform.claude.com/settings/billing",
           "openai": "https://platform.openai.com/settings/organization/billing/overview"}
_MONTHS = {name: i for i, name in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_cache: dict = {"em": 0.0, "barras": []}
_lock = threading.Lock()


def _when(text: str, now: datetime) -> str:
    """"Dec 3, 12:39pm (America/Fortaleza)" vira "hoje às 12:39". Se o formato mudar, mostra como veio."""
    found = re.match(r"(?:(\w{3})\w* (\d+)(?:, \d{4})?(?:,| at)? )?(\d{1,2})(?::(\d\d))?\s*(am|pm)", text.strip(), re.I)
    if not found or (found[1] and found[1].lower() not in _MONTHS):
        return text.split("(")[0].strip()
    hour = int(found[3]) % 12 + (12 if found[5].lower() == "pm" else 0)
    clock = f"{hour:02d}:{found[4] or '00'}"
    if not found[1]:
        return f"às {clock}"
    day = (int(found[2]), _MONTHS[found[1].lower()])
    for distance, name in ((0, "hoje"), (1, "amanhã")):
        other = now + timedelta(days=distance)
        if day == (other.day, other.month):
            return f"{name} às {clock}"
    return f"em {day[0]:02d}/{day[1]:02d} às {clock}"


def read_plan(text: str, now: datetime | None = None) -> list[dict]:
    """As linhas "Current session: 87% used · resets Dec 3, 12:39pm" em barras para a tela."""
    bars = []
    for name, used, resets in re.findall(r"^Current ([^:\n]+):\s*(\d+)% used(?:\s*·\s*resets ([^\n]+))?", text, re.M):
        model = re.search(r"\((.+)\)", name)
        title = "Sessão de 5 horas" if name.startswith("session") else "Semana"
        if model and model[1] != "all models":
            title += f" ({model[1]})"
        bars.append({"nome": title, "usado": min(100, int(used)), "renova": _when(resets, now or datetime.now()) if resets else ""})
    return bars


def _ask_claude_code() -> list[dict]:
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    run = subprocess.run([shutil.which("claude") or "claude", "-p", "/usage", "--output-format", "json",
                          "--no-session-persistence", "--strict-mcp-config"], capture_output=True, text=True, encoding="utf-8",
                         errors="replace", stdin=subprocess.DEVNULL, timeout=30, env=env, cwd=tempfile.gettempdir())
    return read_plan(str(json.loads(run.stdout).get("result", "")))


def plan_bars() -> list[dict]:
    """Guarda por 1 min, para várias telas abertas não chamarem o Claude Code toda hora. Vazio se ele não informar."""
    with _lock:
        if time.monotonic() - _cache["em"] > KEEP_SECONDS or not _cache["em"]:
            try:
                bars = _ask_claude_code()
            except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
                bars = []
            _cache.update(em=time.monotonic(), barras=bars)
        return _cache["barras"]


def status(settings: AISettings | None = None) -> dict:
    """{"barras": [{"nome", "usado", "renova", "detalhe"}], "hoje": tokens do Pajau, "link", "assinatura", "pior"}."""
    settings = settings or load_ai_settings()
    subscription = settings.provider == "claude-code"
    if subscription:
        bars = plan_bars()
    else:
        spent, limit = usage.spent_today(), settings.daily_limit_usd
        bars = [{"nome": "Seu limite de hoje no Pajau", "usado": min(100, round(100 * spent / limit)), "renova": "à meia-noite",
                 "detalhe": f"US$ {spent:.2f} de US$ {limit:.2f}"}] if limit > 0 else []
    return {"barras": bars, "hoje": usage.today_tokens(subscription), "assinatura": subscription,
            "gasto": usage.spent_today(), "sem_preco": not subscription and settings.model not in usage.PRICES_PER_MTOK,
            "link": BILLING.get(settings.provider, ""), "pior": max(bars, key=lambda b: b["usado"], default=None)}
