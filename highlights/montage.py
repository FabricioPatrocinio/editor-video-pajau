"""A montagem: a abertura prende? o final fecha? O fiscal (ai/check.py) olha e aponta; aqui o plano é mudado.

Só contas com os trechos, sem IA e sem FFmpeg. Nada do que é proibido pelo pedido entra por aqui.
"""
from __future__ import annotations

MIN_PIECE = 3.0
TEASER = 6.0   # vídeo longo: amostra do melhor momento antes de a história começar
SHORT_TEASER = 3.0  # no Short: só até o impacto, para a pessoa ficar e ver o resto
SKIP = 8.0     # dois pedaços da mesma luta separados por menos que isto, sem nada proibido no meio, viram um só
REACH = {"9:16": 25.0, "16:9": 12.0}  # quanto cada lado de um trecho pode crescer para a cena correr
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
    short = aspect == "9:16"
    if not short or index < len(clean):  # a luta não sai da ordem: só uma amostra dela vem antes
        teaser = {**item, "start": at, "end": round(min(item["end"], at + (SHORT_TEASER if short else TEASER)), 2),
                  "chapter": clean[0].get("chapter", ""), "transition": "corte", "kind": "amostra", "reason": f"Amostra do melhor momento para prender logo no início{why}."}
        first = {**clean[0], "transition": "flash" if short else "fade_preto"}
        return [teaser, first] + clean[1:], [s for s in spare if s is not item], \
            f"Abertura: uma amostra de {_time(at)} antes de a história começar{why}."
    opening = {**item, "start": at, "transition": "corte"}
    spare.remove(item)  # uma reserva abre; a abertura fraca vira reserva se não couber (ou se for só ela, continua)
    rest = clean
    if len(clean) > 1 and _length(clean) + opening["end"] - opening["start"] > target:
        rest, spare = clean[1:], [clean[0]] + spare
    extra = _length([opening] + rest) - target
    if extra > target * 0.1:
        opening["end"] = round(max(opening["start"] + MIN_PIECE, opening["end"] - extra), 2)
    return [opening] + rest, spare, f"Abertura: entrou o momento de {_time(at)}{why}."


def preview(clean: list[dict], hits: list[dict], ranges: list[tuple]) -> tuple[list[dict], str]:
    """Short de luta: abre com 1,5 a 3 s do golpe mais forte, cortado logo antes do impacto, e então um corte seco para
    o começo da luta. Não entra se a abertura já é uma amostra ou se esse golpe já aparece nos 3 primeiros segundos.
    `hits`: [{"em", "forca"}] do fiscal; só golpes bonitos (forca 2 ou 3) dentro do que está no vídeo."""
    if not clean or clean[0].get("kind") == "amostra":
        return clean, ""
    found = [(hit, item) for hit in hits if hit.get("forca", 0) >= 2
             for item in clean if not item.get("cinematic") and item["start"] + 1.5 < hit["em"] <= item["end"]]
    if not found:
        return clean, ""
    hit, item = max(found, key=lambda pair: (pair[0]["forca"], pair[0]["em"]))  # empate: o mais tarde, o golpe final
    shown = _length(clean[:clean.index(item)]) + hit["em"] - item["start"]
    if shown <= SHORT_TEASER:
        return clean, ""
    end = round(hit["em"] - 0.15, 2)
    start = round(max(item["start"], end - 2.5), 2)
    if end - start < 1.5 or not _free(start, end, ranges):
        return clean, ""
    teaser = {**item, "start": start, "end": end, "chapter": clean[0].get("chapter", ""), "transition": "corte",
              "kind": "amostra", "effect": "", "impact": 0, "reason": "Prévia do golpe mais forte, até logo antes do impacto."}
    return [teaser, {**clean[0], "transition": "corte"}] + clean[1:], \
        f"Abertura: prévia do golpe de {_time(hit['em'])}, e então a luta desde o começo."


SPEECH_REACH = 1.5  # quanto o começo ou o fim anda para não cortar uma frase no meio


def whole_speech(clean: list[dict], spans: list[tuple[float, float]], ranges: list[tuple]) -> list[dict]:
    """#47: começo e fim de cada trecho fora do meio de uma frase (frases da transcrição, em segundos da live).
    Prefere incluir a frase inteira; se ela passa do alcance, sai dela. Só anda até 1,5 s, nunca para dentro de algo
    proibido ou de outro trecho, e a prévia (que acaba de propósito antes do golpe) fica como está."""
    out = list(clean)
    for index, item in enumerate(out):
        if item.get("kind") == "amostra":
            continue
        others = [o for o in out if o is not item and o.get("kind") != "amostra"]
        start, end = item["start"], item["end"]
        inside = lambda x: next(((a, b) for a, b in spans if a + 0.1 < x < b - 0.1), None)
        found = inside(start)
        if found:
            a, b = found
            if start - a <= SPEECH_REACH and _free(a - 0.15, start, ranges, others):
                start = round(max(0.0, a - 0.15), 2)
            elif b - start <= SPEECH_REACH and end - (b + 0.05) >= MIN_PIECE:
                start = round(b + 0.05, 2)
        found = inside(end)
        if found:
            a, b = found
            if b - end <= SPEECH_REACH and _free(end, b + 0.2, ranges, others):
                end = round(b + 0.2, 2)
            elif end - a <= SPEECH_REACH and (a - 0.1) - start >= MIN_PIECE:
                end = round(a - 0.1, 2)
        if (start, end) != (item["start"], item["end"]):
            out[index] = {**item, "start": start, "end": end}
    return out


FALL_AFTER = 2.5  # depois do golpe final do boss: o resultado na tela


def after_fall(clean: list[dict], falls: list[float], ranges: list[tuple]) -> tuple[list[dict], list[str]]:
    """#48: o trecho que chega perto do golpe final de um boss (até 6 s antes) não acaba antes dele: vai até 2,5 s
    depois. Só cresce, nunca corta; e só se o pedaço a mais está livre (nada proibido, nenhum outro trecho)."""
    clean, notes = list(clean), []
    for fall in falls:
        for index, item in enumerate(clean):
            if item.get("cinematic") or item.get("kind") == "amostra" or not fall - 6 <= item["end"] < fall + FALL_AFTER \
                    or item["start"] >= fall:
                continue
            others = [o for o in clean if o is not item and o.get("kind") != "amostra"]
            end = round(fall + FALL_AFTER, 2)
            if _free(item["end"], end, ranges, others):
                clean[index] = {**item, "end": end}
                notes.append(f"Final: vai até o golpe final do boss em {_time(fall)}, medido na barra de vida dele.")
    return clean, notes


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
        # No meio da cena, pausa de 2 s é respiro e não parte morta: cortar ali só fatia a luta.
        dead = [(a, b, "parte morta") for a, b in verdict["mortas"]
                if b - a >= 3 or a <= item["start"] + 0.5 or b >= item["end"] - 0.5]
        pieces, gone = cut([item], dead)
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


def _fixed(item: dict) -> bool:
    """Amostra da abertura e cena do jogo: não crescem nem se juntam com a jogada vizinha."""
    return item.get("kind") == "amostra" or bool(item.get("cinematic"))


def _join(items: list[dict], ranges: list[tuple], room: float) -> list[dict]:
    """Junta pedaços vizinhos da mesma cena quando não há nada proibido entre eles."""
    result: list[dict] = []
    for item in items:
        last = result[-1] if result else None
        gap = item["start"] - last["end"] if last else -1
        others = [o for o in items if o is not item and o.get("kind") != "amostra" and
                  not (last and last["start"] <= o["start"] < last["end"])]
        if last and last["id"] == item["id"] and not _fixed(last) and not _fixed(item) and -0.05 <= gap <= SKIP and \
                gap <= max(room, 0.05) and (gap <= 0.05 or _free(last["end"], item["start"], ranges, others)):
            room -= max(0.0, gap)
            result[-1] = {**last, "end": item["end"],
                          "confidence": max(last.get("confidence") or 0, item.get("confidence") or 0)}
        else:
            result.append(item)
    return result


def _grow(items: list[dict], ranges: list[tuple], limits: dict[str, tuple[float, float]], target: float,
          reach: float, lead: bool = False) -> list[dict]:
    """Deixa os trechos correrem, para os lados que estão limpos, até a duração pedida. O começo do primeiro e o fim do
    último são a abertura e o final escolhidos: não mudam. lead: em último caso o primeiro pode começar antes (só antes de
    o fiscal conferir a abertura)."""
    items = [dict(item) for item in items]
    used: dict[tuple[int, str], float] = {}
    while target - _length(items) >= 1:
        options = []
        for index, item in enumerate(items):
            if _fixed(item) or item["id"] not in limits:
                continue
            low, high = limits[item["id"]]
            others = [o for o in items if o is not item and o.get("kind") != "amostra"]
            walls = ranges + [(o["start"], o["end"]) for o in others]
            for side in ("end", "start"):
                if (side == "end" and index == len(items) - 1) or (side == "start" and index == 0 and not lead):
                    continue
                if side == "end":
                    wall = min([a for a, b, *_ in walls if b > item["end"]] + [high])
                    room = wall - item["end"]
                else:
                    wall = max([b for a, b, *_ in walls if a < item["start"]] + [low])
                    room = item["start"] - wall
                room = min(room, reach - used.get((id(item), side), 0.0))
                meets = any(abs(o["start" if side == "end" else "end"] - wall) < 0.01 for o in others)
                if room >= 1:
                    options.append((index == 0 and side == "start", not meets, room if meets else -room, index, side, room))
        if not options:
            break
        *_, index, side, room = min(options)  # primeiro o que emenda dois pedaços; depois, onde há mais cena limpa
        step = min(room, target - _length(items))
        item = items[index]
        item[side] = round(item[side] + (step if side == "end" else -step), 2)
        used[(id(item), side)] = used.get((id(item), side), 0.0) + room
    return items


def flow(clean: list[dict], spare: list[dict], ranges: list[tuple], limits: dict[str, tuple[float, float]], target: float,
         aspect: str, grow: bool = True, lead: bool = False) -> tuple[list[dict], list[dict]]:
    """Menos fatias e cenas que correm: junta os vizinhos, troca migalhas por mais tempo das cenas boas e, se ainda faltar
    vídeo, deixa os trechos crescerem onde está limpo e chama reservas. Nunca passa da duração pedida."""
    if not clean:
        return clean, spare
    full = 0.97 * target
    spread = (lambda items: _join(_grow(items, ranges, limits, full, REACH[aspect], lead), ranges, 1.1 * target - _length(items))) \
        if grow else (lambda items: items)
    clean, spare = _join(clean, ranges, 1.1 * target - _length(clean)), list(spare)
    small = 5.0 if aspect == "9:16" else 6.0
    while len(clean) > 2:  # migalha no meio: só sai se o resto der conta da duração
        crumbs = [i for i in clean[1:-1] if i["end"] - i["start"] < small and not _fixed(i)]
        if not crumbs:
            break
        worst = min(crumbs, key=lambda i: i["end"] - i["start"])
        rest = [i for i in clean if i is not worst]
        if _length(spread(rest)) < min(0.9 * target, _length(spread(clean)) - 0.5):
            break
        clean, spare = _join(rest, ranges, 1.1 * target - _length(rest)), spare + [worst]
    clean = spread(clean)
    for item in sorted(spare, key=lambda i: i["start"] - i["end"]):
        size = item["end"] - item["start"]
        if _length(clean) < 0.9 * target and _length(clean) + size <= 1.05 * target and size >= MIN_PIECE and \
                _free(item["start"], item["end"], [], [o for o in clean if o.get("kind") != "amostra"]):
            clean = insert(clean, {**item, "reserva": False} if "reserva" in item else item)
            spare.remove(item)
    clean = _join(clean, ranges, 1.1 * target - _length(clean))
    inside = lambda i: any(i["start"] < o["end"] and o["start"] < i["end"] for o in clean)
    return clean, [i for i in spare if not inside(i)]


def cutscenes(clean: list[dict], asked: list[str], target: float, aspect: str) -> tuple[list[dict], list[dict]]:
    """Cena do jogo (sem o jogador no controle) é tempero: no Short, só um pedaço curto da vitória (o encontro só se o
    pedido quiser: abrir com cutscene fez o público arrastar, 20/12/2026); no vídeo longo,
    até 30 s do encontro (a provocação antes da luta) e 20 s da vitória. `asked` é o que o pedido
    quer: "encontro", "vitoria", "todas" ou "nenhuma". Do encontro fica o fim, que emenda na luta; da vitória, o começo."""
    if "todas" in asked or not any(not i.get("cinematic") for i in clean):
        return clean, []
    short = aspect == "9:16"
    # Vídeo longo conta a história: o encontro com a troca de farpas e a vitória entram inteiros até esse limite.
    most = {"encontro": 30.0 if "encontro" in asked or not short else 0.0,
            "vitoria": 20.0 if "vitoria" in asked or not short else 10.0, "outra": 0.0}
    if "nenhuma" in asked:
        most = dict.fromkeys(most, 0.0)
    if short:
        most = {kind: value / 3 for kind, value in most.items()}
    scenes = {(i["id"], i["cinematic"]) for i in clean if i.get("cinematic")}
    total = sum(min(most.get(kind, 0.0), sum(i["end"] - i["start"] for i in clean if (i["id"], i.get("cinematic")) == (name, kind)))
                for name, kind in scenes)
    scale = min(1.0, 0.2 * target / total) if total else 1.0
    left = {scene: most.get(scene[1], 0.0) * scale for scene in scenes}
    kept, removed = {}, []
    for index in sorted(range(len(clean)), key=lambda n: -n if clean[n].get("cinematic") == "encontro" else n):
        item = clean[index]
        if not item.get("cinematic"):
            kept[index] = item
            continue
        scene, size = (item["id"], item["cinematic"]), item["end"] - item["start"]
        allowed = min(size, left[scene])
        allowed = size if size - allowed < 1 else allowed
        left[scene] -= allowed
        if allowed < MIN_PIECE:
            removed.append({"tipo": "cena do jogo fora do pedido", "de": item["start"], "ate": item["end"]})
            continue
        new = {**item, "start": round(item["end"] - allowed, 2)} if scene[1] == "encontro" else \
            {**item, "end": round(item["start"] + allowed, 2)}
        if allowed < size:
            low, high = (item["start"], new["start"]) if scene[1] == "encontro" else (new["end"], item["end"])
            removed.append({"tipo": "cena do jogo longa", "de": low, "ate": high})
        kept[index] = new
    return [kept[i] for i in sorted(kept)], removed


def effects(clean: list[dict], hits: list[dict], aspect: str, slow: str = "", zoom: bool = True) -> list[dict]:
    """Câmera lenta nos golpes mais fortes e zoom nos bons. `hits`: [{"em", "forca" 1 a 3}]. Poucos: efeito demais cansa.
    slow = "sim" ou "nao" se o pedido falou de câmera lenta."""
    clean = [{**item, "impact": 0.0, "effect": ""} for item in clean]
    total, short = _length(clean), aspect == "9:16"
    # Pedido de câmera lenta ("o issen em câmera lenta"): todos os golpes fortes, não só um.
    slows = 0 if slow == "nao" else max(2, round(total / (15 if short else 30))) if slow == "sim" else \
        max(1, round(total / (45 if short else 90)))
    zooms = 0 if not zoom else max(1, round(total / (15 if short else 30)))
    home = lambda t: next((n for n, i in enumerate(clean) if i.get("kind") != "amostra" and not i.get("cinematic") and
                           i["start"] + 0.5 <= t <= i["end"] - 0.3), None)
    ranked = sorted((h for h in hits if home(h["em"]) is not None),
                    key=lambda h: (-h["forca"], home(h["em"]) != len(clean) - 1, h["em"]))
    for hit in ranked:
        item = clean[home(hit["em"])]
        if item["effect"]:  # um por trecho: o mais forte
            continue
        if slows and (hit["forca"] == 3 or slow == "sim"):
            item["effect"], slows = "lenta", slows - 1
        elif zooms and hit["forca"] >= 2:
            item["effect"], zooms = "zoom", zooms - 1
        else:
            continue
        item["impact"] = round(hit["em"], 2)
    return clean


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
