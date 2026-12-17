"""Título, descrição, hashtag, gancho e capa só alegam um feito ("sem tomar dano", "de primeira") quando ele é verdade.

Verdade = medido na luta inteira da gravação (barra de vida sem cair, sem morte), não só nos trechos da montagem, ou
contado pelo criador no pedido ("venci de primeira"). Medição que contradiz o criador vence, e a tela avisa.
"""
from __future__ import annotations

import re
import unicodedata

_KINDS = {
    "sem tomar dano": r"sem\s*(?:(?:tomar|levar|sofrer|receber|perder)\s*(?:\w+\s+){0,2})?(?:danos?|vida)\b"
                      r"|(?:zero|nenhum|0)\s*danos?\b|no[\s-]*damage\b|damageless\b"
                      r"|\bsem\s*apanhar\b"
                      r"|\bflawless(?:ly)?\b|\buntouched\b|\bunscathed\b|\bunharmed\b|\bdamage[\s-]*free\b"
                      r"|\bwithout\s+(?:(?:taking|getting|receiving)\s+)?(?:any\s+|a\s+single\s+)?damage\b"
                      r"|\b(?:didn['’]?t|did\s+not|never)\s+(?:take|took)\s+(?:any\s+)?damage\b"
                      r"|\bnao\s+(?:tomei|levei|sofri|perdi)\s+(?:(?:nenhum\w*|um|uma|nada de)\s+)?(?:dano|vida)\b",
    "sem levar golpe": r"sem\s*(?:(?:tomar|levar|sofrer|receber)\s*(?:\w+\s+){0,2})?(?:golpes?|hits?)\b"
                       r"|(?:zero|nenhum|0)\s*(?:golpes?|hits?)\b|no[\s-]*hits?\b|hitless\b"
                       r"|\bwithout\s+(?:(?:getting|being|taking)\s+)?(?:a\s+(?:single\s+)?|any\s+)?hits?\b"
                       r"|\b(?:never|didn['’]?t|did\s+not)\s+(?:got|get|take|took)\s+(?:a\s+(?:single\s+)?|any\s+)?hits?\b"
                       r"|\bnao\s+(?:tomei|levei|sofri)\s+(?:(?:nenhum\w*|um)\s+)?(?:golpe|hit)\b",
    "sem morrer": r"sem\s*(?:morrer|mortes?)\b|(?:zero|nenhuma|0)\s*mortes?\b|no[\s-]*deaths?\b|deathless\b|\bnao\s+morri\b"
                  r"|\binvict[oa]s?\b|\bwithout\s+(?:dying|(?:a\s+(?:single\s+)?|any\s+)?deaths?)\b"
                  r"|\b(?:never|didn['’]?t|did\s+not)\s+die[d]?\b|\bundefeated\b|\bunbeaten\b",
    "de primeira": r"de\s*primeira\b|(?:na|em)\s*(?:uma\s*)?(?:primeira|unica)\s*tentativa|(?:first|1st|one|single)[\s-]*(?:try|attempt)\b",
    "recorde": r"recorde?\s*mundial|world\s*record",
}
_CLAIM = re.compile("|".join(_KINDS.values()))
# Contar um feito ("venci sem tomar dano") é diferente de pedir um corte ("só cenas sem tomar dano").
_TOLD = re.compile(r"\b(venci|matei|passei|zerei|ganhei|derrotei|fiz|consegui|terminei|finalizei|joguei|completei|foi"
                   r"|nao\s+(?:tomei|levei|sofri|perdi|morri))\b")
_ORDER = re.compile(r"\b(quero|queria|quer|pegu?\w*|ignor\w*|evit\w*|tir[ae]\w*|cort\w*|mostr\w*|cenas?|trechos?|partes?"
                    r"|momentos?|onde|quando|so\s+as?|apenas)\b")


def _plain(text: str) -> str:
    """Sem acento e minúsculo, com o MESMO número de letras do original (para cortar no lugar certo)."""
    return "".join(unicodedata.normalize("NFD", c)[0].lower()[:1] or c for c in text)


def kinds(text: str) -> set[str]:
    plain = _plain(text or "")
    return {name for name, pattern in _KINDS.items() if re.search(pattern, plain)}


def claims(text: str, proven: set[str] | frozenset = frozenset()) -> bool:
    """O texto alega algum feito que não está entre os comprovados?"""
    return bool(kinds(text) - set(proven))


def told(request: str) -> set[str]:
    """Feitos que o criador contou no pedido, como fato e não como instrução de corte."""
    found: set[str] = set()
    for clause in re.split(r"[.;,\n!?]", request or ""):
        plain = _plain(clause)
        if _TOLD.search(plain) and not _ORDER.search(plain):
            found |= kinds(clause)
    return found


def prove(measured: dict[str, bool | None], request: str) -> tuple[set[str], list[str]]:
    """Junta medição e relato. measured: feito -> True (comprovado), False (desmentido) ou None (não deu para medir)."""
    said = told(request)
    denied = {name for name in said if measured.get(name) is False}
    if measured.get("sem tomar dano") is False and "sem levar golpe" in said:
        denied.add("sem levar golpe")
    proven = {name for name, ok in measured.items() if ok} | (said - denied)
    return proven, [f'⚠️ Você contou que foi "{name}", mas a barra de vida mostra o contrário na gravação. '
                    "Não usei isso nos textos." for name in sorted(denied)]


def trim(text: str, proven: set[str] | frozenset = frozenset()) -> str:
    """Tira só a alegação não comprovada. Se o que sobra não se sustenta como frase, devolve vazio."""
    text = text or ""
    if not claims(text, proven):
        return text
    for match in reversed(list(_CLAIM.finditer(_plain(text)))):
        if kinds(match.group()) <= set(proven):
            continue
        text = text[:match.start()] + text[match.end():]
    text = re.sub(r"\(\s*\)|\[\s*\]", "", text)
    text = re.sub(r"\s*[|:–—-]\s*(?=[|:–—-]|$)", " ", re.sub(r"\s+", " ", text)).strip(" ,;|:–—-")
    text = re.sub(r"(?:\s+(?:e|com|em|no|na|de|do|da|o|a|and|with|on|in|my|the|an|at|by|was|is))+[\s!?.]*$", "", text, flags=re.I).strip()
    return text if len(text.split()) >= 3 else ""


def clean_publication(publication: dict, fallback_title: str = "Melhores momentos",
                      proven: set[str] | frozenset = frozenset()) -> dict:
    """Títulos, descrição, hashtags, gancho e textos de capa, só com os feitos comprovados."""
    result = dict(publication or {})
    result["feitos"] = sorted(proven)
    if result.get("titles"):
        titles = [t for t in dict.fromkeys(trim(str(t), proven) for t in result["titles"]) if t]
        result["titles"] = titles or [fallback_title]
    if result.get("description"):
        sentences = re.split(r"(?<=[.!?…])(\s+)", str(result["description"]))
        result["description"] = re.sub(" {2,}", " ", "".join(s for s in sentences if not claims(s, proven))).strip()
    if result.get("hashtags"):
        result["hashtags"] = [tag for tag in result["hashtags"] if not claims(str(tag).lstrip("#"), proven)]
    if claims(str(result.get("hook") or ""), proven):
        result["hook"] = ""
    result["covers"] = [c for c in result.get("covers") or [] if isinstance(c, dict) and not claims(str(c.get("text", "")), proven)]
    return result
