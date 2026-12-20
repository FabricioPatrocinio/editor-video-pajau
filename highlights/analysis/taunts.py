"""Provocações na fala do jogo: a humilhação do chefe é o que mais segura Short de jogo de ação (pesquisa de 20/12/2026).

A transcrição do Pajau é em português, então a fala em inglês do personagem às vezes vem traduzida ("Is that all?" vira
"É tudo isso?"): as duas formas contam. Sem IA: só procura as frases conhecidas no texto já transcrito.
"""
from __future__ import annotations

import re
import unicodedata

# Frases curtas e marcantes de provocação (DMC5: Vergil, Dante, Nero; e as genéricas de jogo de ação), em inglês e como o
# Whisper costuma traduzir. Minúsculas, sem acento.
PHRASES = (
    "you're not worthy", "not worthy as my opponent", "where is your motivation", "scum", "i need more power",
    "is that all", "come on", "be gone", "begone", "pathetic", "you're finished", "out of my way", "how boring",
    "let's have some fun", "too easy", "is that it", "get lost", "go to hell", "it's over", "you shall die",
    "jackpot", "sweet", "this is gonna be fun", "show me your motivation", "foolishness",
    "nao e digno", "nao e um oponente digno", "cade sua motivacao", "onde esta sua motivacao", "escoria",
    "preciso de mais poder", "e tudo isso", "so isso", "patetico", "desapareca", "fora do meu caminho",
    "va para o inferno", "acabou", "facil demais", "vamos nos divertir",
)


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return re.sub(r"\s+", " ", "".join(c for c in text if not unicodedata.combining(c))).replace("’", "'")


def find(transcript: str | None) -> list[str]:
    """As provocações que aparecem no texto, na ordem da lista, sem repetir. Palavra inteira: "acabou" não pega "acabouse"."""
    if not transcript:
        return []
    plain = _plain(re.sub(r"\[t=[\d.]+\]", " ", transcript))
    found = []
    for phrase in PHRASES:
        if re.search(rf"(?<![a-z']){re.escape(phrase)}(?![a-z])", plain) and phrase not in found:
            found.append(phrase)
    return found
