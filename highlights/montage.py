"""A montagem: a abertura prende? o final fecha? O fiscal (ai/check.py) olha e aponta; aqui o plano é mudado.

Só contas com os trechos, sem IA e sem FFmpeg. Nada do que é proibido pelo pedido entra por aqui.
"""
from __future__ import annotations

MIN_PIECE = 3.0
TEASER = 6.0   # vídeo longo: amostra do melhor momento antes de a história começar
TAIL = 5.0     # quanto a mais, depois do corte, o fiscal vê do final (para a cena poder acabar)


def _length(items: list[dict]) -> float:
    return sum(item["end"] - item["start"] for item in items)


def _free(low: float, high: float, ranges: list[tuple], others: list[dict] = ()) -> bool:
    return all(b <= low or a >= high for a, b, *_ in ranges) and \
        all(o["end"] <= low or o["start"] >= high for o in others)


def _time(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes // 60}:{minutes % 60:02d}:{secs:02d}" if minutes >= 60 else f"{minutes}:{secs:02d}"


def open_strong(clean: list[dict], spare: list[dict], verdict: dict, ranges: list[tuple], aspect: str, target: float,
                keep_order: bool) -> tuple[list[dict], list[dict], str]:
    """verdict = {"forte", "trecho" (posição em clean + spare), "inicio", "motivo"}."""
    clean, spare, index, at = list(clean), list(spare), verdict["trecho"], verdict["inicio"]
    if verdict["forte"] or not clean or not 0 <= index < len(clean) + len(spare):
        return clean, spare, ""
    pool = clean + spare
    item = pool[index]
    at = round(max(item["start"], min(at, item["end"] - MIN_PIECE)), 2)
    if item["end"] - at < MIN_PIECE or not _free(at, at + MIN_PIECE, ranges):
        return clean, spare, ""
    why = f" ({verdict['motivo']})" if verdict["motivo"] else ""
    if index == 0:
        if at - item["start"] < 0.4:
            return clean, spare, ""
        clean[0] = {**item, "start": at}
        return clean, spare, f"Abertura: começa direto em {_time(at)}{why}."
    if keep_order or index == len(clean) - 1:  # o último trecho é o final: não se entrega na abertura
        return clean, spare, ""
    if aspect != "9:16":
        teaser = {**item, "start": at, "end": round(min(item["end"], at + TEASER), 2), "chapter": clean[0].get("chapter", ""),
                  "transition": "corte", "reason": f"Amostra do melhor momento para prender logo no início{why}."}
        first = {**clean[0], "transition": "fade_preto"}
        return [teaser, first] + clean[1:], [s for s in spare if s is not item], \
            f"Abertura: uma amostra de {_time(at)} antes de a história começar{why}."
    opening = {**item, "start": at, "transition": "corte"}
    if index < len(clean):  # um trecho do meio vai para a frente
        rest = [other for other in clean if other is not item]
        return [opening] + rest, spare, f"Abertura: o momento de {_time(at)} foi para o começo{why}."
    spare.remove(item)  # uma reserva abre; a abertura fraca vira reserva se não couber (ou se for só ela, continua)
    rest = clean
    if len(clean) > 1 and _length(clean) + opening["end"] - opening["start"] > target:
        rest, spare = clean[1:], [clean[0]] + spare
    extra = _length([opening] + rest) - target
    if extra > target * 0.1:
        opening["end"] = round(max(opening["start"] + MIN_PIECE, opening["end"] - extra), 2)
    return [opening] + rest, spare, f"Abertura: entrou o momento de {_time(at)}{why}."


def close_strong(clean: list[dict], spare: list[dict], verdict: dict, ranges: list[tuple], limits: dict[str, float],
                 aspect: str, target: float, keep_order: bool) -> tuple[list[dict], list[dict], str]:
    """verdict = {"forte", "trecho", "fim", "motivo"}. `limits`: até onde vai cada candidato na gravação."""
    clean, spare, index = list(clean), list(spare), verdict["trecho"]
    pool = clean + spare
    if not clean or not 0 <= index < len(pool):
        return clean, spare, ""
    item, last, note = pool[index], len(clean) - 1, ""
    why = f" ({verdict['motivo']})" if verdict["motivo"] else ""
    if index != last and not verdict["forte"]:
        later = all(item["start"] >= other["end"] for other in clean if other is not item)
        fits = index < len(clean) or _length(clean) + item["end"] - item["start"] <= target * 1.1
        if index == 0 or not fits or not (later or (aspect == "9:16" and not keep_order)):
            return clean, spare, ""
        clean = [other for other in clean if other is not item] + [item]
        spare = [other for other in spare if other is not item]
        note = f"Final: termina no momento de {_time(item['start'])}{why}."
    elif index != last:
        return clean, spare, ""
    item = clean[-1]
    end = min(verdict["fim"], item["end"] + TAIL, limits.get(item["id"], item["end"]))
    if aspect == "9:16":  # no Short a duração é limite: só 10% de folga para a cena acabar
        end = min(end, max(item["end"], item["end"] + target * 1.1 - _length(clean)))
    end = round(end, 2)
    if end > item["end"] + 0.3 and _free(item["end"], end, ranges, clean[:-1]):
        spare = [other for other in spare if other["end"] <= item["start"] or other["start"] >= end]
        note = note or f"Final: deixei a cena acabar, mais {end - item['end']:.1f} s{why}."
        clean[-1] = {**item, "end": end}
    elif not verdict["forte"] and end < item["end"] - 0.3 and end - item["start"] >= MIN_PIECE:
        note = note or f"Final: termina em {_time(end)}, no ponto mais forte{why}."
        clean[-1] = {**item, "end": end}
    return clean, spare, note


def _scene(item: dict) -> tuple:
    return item.get("id"), item.get("reason")


def insert(clean: list[dict], item: dict) -> list[dict]:
    """Põe uma reserva na ordem da gravação: nem antes da abertura, nem depois do final, nem no meio de uma cena que foi
    cortada em pedaços."""
    def joined(i: int) -> bool:
        return 0 < i < len(clean) and _scene(clean[i - 1]) == _scene(clean[i]) and \
            0 <= clean[i]["start"] - clean[i - 1]["end"] < 8
    free = [i for i in range(1, len(clean)) if not joined(i)]
    if not free:  # é uma cena só
        free = [0, len(clean)]
    wanted = next((i for i, other in enumerate(clean) if other["start"] > item["start"]), len(clean))
    place = min(free, key=lambda i: abs(i - wanted))
    return clean[:place] + [item] + clean[place:]


def polish(clean: list[dict], spare: list[dict], verdicts: dict[int, dict], target: float, cut) \
        -> tuple[list[dict], list[dict], list[dict], list[str]]:
    """Aplica as notas do diretor (ai/director.py; posições em clean + spare): cena fraca sai, parte morta é cortada e as
    melhores reservas entram até perto da duração. `cut(items, ranges)` é rules.enforce. Devolve também o que saiu."""
    removed, kept, good, broken = [], [], [], set()
    for index, item in enumerate(clean + spare):
        verdict = verdicts.get(index)
        if not verdict:  # sem nota: o plano continua como está, mas reserva não conferida não entra sozinha
            (kept if index < len(clean) else good).append((1, [item]))
            continue
        if verdict["nota"] < 2:
            if index < len(clean):
                removed.append({"tipo": f"cena fraca: {verdict['o_que']}", "de": item["start"], "ate": item["end"]})
                broken.add(_scene(item))
            continue
        pieces, gone = cut([item], [(a, b, "parte morta") for a, b in verdict["mortas"]])
        if index < len(clean):
            removed += gone
            kept.append((verdict["nota"], pieces))
        else:
            good.append((verdict["nota"], pieces))
    result = []
    for piece in (piece for _, pieces in kept for piece in pieces):
        # A luta saiu e sobrou só um restinho dela (as almas, o inimigo já caído): sozinho não faz sentido.
        if _scene(piece) in broken and piece["end"] - piece["start"] < 6:
            removed.append({"tipo": "sobra de uma cena que saiu", "de": piece["start"], "ate": piece["end"]})
        else:
            result.append(piece)
    left = []
    for grade, pieces in sorted(good, key=lambda g: -g[0]):
        if grade >= 2 and pieces and _length(result) < 0.9 * target and _length(result) + _length(pieces) <= 1.1 * target:
            for piece in pieces:
                result = insert(result, {**piece, "reserva": False} if "reserva" in piece else piece)
        else:
            left += pieces
    weak = sum(r["tipo"].startswith("cena fraca") for r in removed)
    notes = [f"O diretor assistiu à montagem e tirou {weak} cena{'s' * (weak > 1)} sem graça."] if weak else []
    return result, left[:5], removed, notes


def windows(clean: list[dict], spare: list[dict], limits: dict[str, float], full: bool,
            peaks=lambda start, end: []) -> list[dict]:
    """O que o fiscal vai olhar. full = os trechos inteiros (Short com regras); senão, só a abertura, o final
    e 4 outros começos possíveis, para gastar pouco."""
    result = []
    for index, item in enumerate(clean + spare):
        last = index == len(clean) - 1
        tail = max(item["end"], min(item["end"] + TAIL, limits.get(item["id"], item["end"]))) if last else item["end"]
        result.append({"indice": index, "de": item["start"], "ate": tail, "corte": item["end"],
                       "papel": "final" if last and index else "abertura" if index == 0 else
                                "meio" if index < len(clean) else "reserva"})
    if full:
        return result
    middle = [w for w in result if w["papel"] == "meio"]
    middle.sort(key=lambda w: -float(clean[w["indice"]].get("confidence") or 0))
    reserve = [w for w in result if w["papel"] == "reserva"]
    chosen = []
    for window in result[:1] + middle[:3] + reserve[: max(1, 4 - len(middle[:3]))]:
        low, high = window["de"], window["ate"]
        if window["papel"] != "abertura" and high - low > 6:
            loud = peaks(low, high)  # o melhor palpite de onde está o impacto é o som
            low = max(low, min(high - 6, low + loud[0] - 2)) if loud else low
        chosen.append({**window, "de": round(low, 2), "ate": round(min(high, low + 6), 2)})
    if len(clean) > 1:
        final = result[len(clean) - 1]
        chosen.append({**final, "de": round(max(final["de"], final["corte"] - 7), 2)})
    elif clean and result[0]["corte"] - chosen[0]["ate"] > 0:  # um trecho só: ele abre e fecha
        chosen.append({**result[0], "papel": "final", "de": round(max(chosen[0]["ate"], result[0]["corte"] - 7), 2)})
    return chosen
