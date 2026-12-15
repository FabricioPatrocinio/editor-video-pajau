"""A hora certa para agendar, mesmo com o relógio do PC errado (Windows sem sincronizar é comum).

O Pajau pergunta a hora a um servidor do Google (o cabeçalho "Date" de uma resposta vazia), guarda a diferença para o
relógio do PC por 10 minutos e corrige toda conta de agenda. Sem internet, vale o relógio do PC, como antes."""
from __future__ import annotations

import threading
import time
from datetime import datetime
from email.utils import parsedate_to_datetime

import httpx

URL = "https://www.googleapis.com/generate_204"
KEEP = 600  # segundos até perguntar de novo
_STATE = {"diferenca": 0.0, "lido": None}
_LOCK = threading.Lock()


def offset() -> float:
    """Quantos segundos o relógio do PC está atrasado (positivo) ou adiantado (negativo)."""
    with _LOCK:
        read = _STATE["lido"]
        if read is not None and time.monotonic() - read < KEEP:  # monotonic: não muda se o relógio do PC mudar
            return _STATE["diferenca"]
        try:
            before = time.time()
            answer = httpx.head(URL, timeout=4)
            after = time.time()
            server = parsedate_to_datetime(answer.headers["date"]).timestamp()
            found = server - (before + after) / 2
            _STATE.update(diferenca=found if abs(found) > 2 else 0.0, lido=time.monotonic())  # o "Date" tem 1 s de precisão
        except Exception:
            _STATE["lido"] = time.monotonic() - KEEP + 60  # sem resposta: tenta de novo daqui a 1 minuto
        return _STATE["diferenca"]


def real_now() -> datetime:
    """Agora, na hora certa e no fuso do PC."""
    return datetime.fromtimestamp(time.time() + offset()).astimezone()


def warning() -> str:
    """Um aviso para a tela, se o relógio do PC está errado em mais de 2 minutos."""
    gap = offset()
    if abs(gap) < 120:
        return ""
    minutes = round(abs(gap) / 60)
    size = f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"
    return (f"O relógio do seu PC está {size} {'atrasado' if gap > 0 else 'adiantado'}. "
            "O Pajau agenda pela hora da internet, então as publicações saem no horário certo.")
