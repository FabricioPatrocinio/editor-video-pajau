"""Nada do que o Pajau escreve pode alegar um feito que o vídeo não prova.

O vídeo é uma montagem: os golpes e as mortes podem ter sido cortados. Então "sem tomar dano", "de primeira" ou
"sem morrer" nunca saem em título, descrição, hashtag, gancho ou capa. Se for verdade, o criador escreve à mão.
"""
from __future__ import annotations

import re
import unicodedata

_CLAIM = re.compile(
    r"sem\s*(?:(?:tomar|levar|sofrer|receber|perder)\s*(?:\w+\s+){0,2})?(?:danos?|golpes?|hits?|vida)\b"
    r"|sem\s*(?:morrer|mortes?|errar)\b"
    r"|(?:zero|nenhum|nenhuma|0)\s*(?:danos?|golpes?|hits?|mortes?|erros?)\b"
    r"|no[\s-]*(?:damage|hit|death)s?\b|(?:damage|hit|death)less\b"
    r"|\bna?o\s+(?:tomei|levei|sofri|perdi|morri|errei)\b(?:\s+(?:nenhum\w*|um|uma|dano|golpe|vida)\b)*"
    r"|de\s*primeira\b|(?:na|em)\s*(?:uma\s*)?(?:primeira|unica)\s*tentativa|(?:first|1st|one)\s*try"
    r"|\binvict[oa]s?\b|recorde?\s*mundial|world\s*record")


def _plain(text: str) -> str:
    """Sem acento e minúsculo, com o MESMO número de letras do original (para cortar no lugar certo)."""
    return "".join(unicodedata.normalize("NFD", c)[0].lower()[:1] or c for c in text)


def claims(text: str) -> bool:
    return bool(_CLAIM.search(_plain(text or "")))


def trim(text: str) -> str:
    """Tira só a alegação. Se o que sobra não se sustenta como frase, devolve vazio."""
    text = text or ""
    if not claims(text):
        return text
    for match in reversed(list(_CLAIM.finditer(_plain(text)))):
        text = text[:match.start()] + text[match.end():]
    text = re.sub(r"\(\s*\)|\[\s*\]", "", text)
    text = re.sub(r"\s*[|:–—-]\s*(?=[|:–—-]|$)", " ", re.sub(r"\s+", " ", text)).strip(" ,;|:–—-")
    text = re.sub(r"\s+(?:e|com|em|no|na|de|do|da|o|a|and|with)[\s!?.]*$", "", text, flags=re.I).strip()
    return text if len(text.split()) >= 3 else ""


def clean_publication(publication: dict, fallback_title: str = "Melhores momentos") -> dict:
    """Títulos, descrição, hashtags, gancho e textos de capa sem alegação que a montagem não prova."""
    result = dict(publication or {})
    if result.get("titles"):
        titles = [t for t in dict.fromkeys(trim(str(t)) for t in result["titles"]) if t]
        result["titles"] = titles or [fallback_title]
    if result.get("description"):
        sentences = re.split(r"(?<=[.!?…])(\s+)", str(result["description"]))
        result["description"] = re.sub(" {2,}", " ", "".join(s for s in sentences if not claims(s))).strip()
    if result.get("hashtags"):
        result["hashtags"] = [tag for tag in result["hashtags"] if not claims(str(tag).lstrip("#"))]
    if claims(str(result.get("hook") or "")):
        result["hook"] = ""
    result["covers"] = [c for c in result.get("covers") or [] if isinstance(c, dict) and not claims(str(c.get("text", "")))]
    return result
