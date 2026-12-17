"""O olheiro: uma vez por live, revê só as lutas contra inimigos comuns, uma foto por segundo, e ANOTA o que aconteceu.

O mapa vê a live de longe (uma foto a cada 3 ou 4 s) e chama toda luta de "luta com inimigos comuns". Aqui a IA só anota
os segundos (quem caiu, quem apanhou, a finalização); quem dá a nota é o PC, com esses números, sempre do mesmo jeito.
Fica guardado em olheiro.json e vale para todos os vídeos da mesma live."""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..analysis.frames import sample_frames
from ..export.sheets import build_timeline_sheets
from . import usage as usage_ledger
from .config import env_flag, load_ai_settings
from .providers import ImagePart, Part, TextPart, get_provider

VERSION = 1
BATCH = 800  # fotos por pergunta
PAD = 6.0
LONGEST = 60.0
PIECE = 60.0  # uma luta longa vai em pedaços: com 7 minutos numa linha só, a IA pulava quase tudo

SCOUT_PROMPT = """\
Você é o olheiro de um editor de vídeos de jogos. Você recebe as lutas de uma live, uma foto por segundo, em sequência (da
esquerda para a direita, de cima para baixo), com o número da luta e o segundo da gravação em cada foto. Compare cada foto
com a anterior e ANOTE o que aconteceu. Não dê opinião nem escolha nada: só os segundos, pelo t= das fotos.
- "quedas": o segundo em que CADA inimigo é derrotado (cai e não levanta, é cortado na finalização, some, vira almas). Um
  número por inimigo; dois que caem juntos são dois números iguais. Inimigo que só recua ou levanta de novo não conta. Só o
  que as fotos mostram: na dúvida, não anote.
- "finalizacoes": segundos de golpe final de cinema dado PELO JOGADOR (câmera de perto, câmera lenta, clarão, corte com
  a tela escurecendo). Se derrota alguém, anote também em "quedas".
- "dominio": os trechos ("de", "ate") de 5 s ou mais em que o jogador ataca quase sem parar e não apanha. "nota" = o maior
  valor que o jogo mostrou na tela no trecho (letra de estilo, número do combo), "" se o jogo não mostra isso;
  "maxima" = true só se é o valor mais alto que o jogo tem. Uma nota alta que se mantém é o próprio jogo dizendo que foi uma boa luta: o trecho vai até ela cair.
- "apanhou": segundos em que o personagem do jogador leva golpe de verdade (é jogado, cai, a vida dele desce).
- "morreu": o segundo em que o personagem do jogador morre, ou 0.
- "boss": true se a luta é contra um boss (barra grande com nome).
- "o_que": o que se vê, em até 20 palavras: o lugar, os inimigos e o golpe mais bonito com o segundo dele.
Se uma parte não tem luta (andando, menu, conversa), não anote nada dela. Responda uma entrada para cada luta recebida.
"""
_RANGES = {"type": "array", "items": {"type": "object", "properties": {"de": {"type": "number"}, "ate": {"type": "number"},
                                                                      "nota": {"type": "string"},
                                                                      "maxima": {"type": "boolean"}},
                                      "required": ["de", "ate", "nota", "maxima"], "additionalProperties": False}}
_SECONDS = {"type": "array", "items": {"type": "number"}}
SCOUT_SCHEMA: dict = {
    "type": "object",
    "properties": {"lutas": {"type": "array", "items": {
        "type": "object",
        "properties": {"luta": {"type": "integer"}, "quedas": _SECONDS, "finalizacoes": _SECONDS,
                       "dominio": _RANGES, "apanhou": _SECONDS,
                       "morreu": {"type": "number"}, "boss": {"type": "boolean"}, "o_que": {"type": "string"}},
        "required": ["luta", "quedas", "finalizacoes", "dominio", "apanhou", "morreu", "boss", "o_que"],
        "additionalProperties": False}}},
    "required": ["lutas"], "additionalProperties": False,
}
SCOUT_JSON = ('Responda só com JSON: {"lutas": [{"luta": 1, "quedas": [12, 15], "finalizacoes": [15], '
              '"dominio": [{"de": 8, "ate": 20, "nota": "", "maxima": false}], "apanhou": [], '
              '"morreu": 0, "boss": false, "o_que": "..."}]}')

FIGHT = re.compile(r"\bluta|inimig|horda|combo|combate|golpe|finaliza|dem[oô]ni|\bonda", re.IGNORECASE)
BOSS = re.compile(r"\bboss|\bchefe|\bchefão", re.IGNORECASE)


def fights(segments: list[dict], hot: list[tuple[float, float]] = (), length: float = 0.0) -> list[tuple[float, float]]:
    """Os pedaços da live que o olheiro vê: as lutas comuns do mapa ("luta"; nos mapas antigos, pela descrição) e o som
    alto que o mapa deixou sem dono. Boss fica de fora: o mapa já separa as tentativas, e ali só cai um."""
    found = []
    for s in segments:
        text = str(s.get("descricao", ""))
        kind = s.get("luta")
        common = kind == "comum" if kind is not None else bool(FIGHT.search(text)) and not BOSS.search(text) \
            and s.get("cena") not in ("encontro", "vitoria")
        if common:
            found.append((float(s["start"]), float(s["end"])))
    for a, b in hot:
        if all(b <= float(s["start"]) or a >= float(s["end"]) for s in segments):
            found.append((a, b))
    merged: list[list[float]] = []
    for a, b in sorted((max(0.0, a - PAD), min(length or b + PAD, b + PAD)) for a, b in found):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged if b - a >= 8]


def _batches(spans: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
    """As lutas em pedaços de até PIECE segundos, em grupos de até BATCH fotos."""
    groups, size = [[]], 0.0
    for a, b in spans:
        count = max(1, round((b - a) / PIECE))
        for n in range(count):
            low, high = a + (b - a) * n / count, a + (b - a) * (n + 1) / count
            if size + high - low > BATCH and groups[-1]:
                groups.append([])
                size = 0.0
            groups[-1].append((round(low), round(high)))
            size += high - low
    return [g for g in groups if g]


def watch(video: str | Path, spans: list[tuple[float, float]], folder: Path, who: str = "",
          progress=lambda fraction, text: None) -> tuple[list[dict], str]:
    """[{"start", "end", "quedas", "finalizacoes", "apanhou", "morreu", "boss", "o_que"}] e o uso de tokens."""
    settings = load_ai_settings()
    usage_ledger.ensure_budget(settings.daily_limit_usd)
    groups, asks = _batches(spans), []
    for number, group in enumerate(groups, 1):
        progress(0.5 * (number - 1) / len(groups), "O olheiro está tirando fotos das lutas, uma por segundo...")
        photos = []
        for n, (a, b) in enumerate(group, 1):
            photos += [(t, p, f"LUTA {n}") for t, p in sample_frames(video, folder / f"{a:.0f}-{b:.0f}", 1.0, a, b - a)]
        parts: list[Part] = []
        for text, sheet in build_timeline_sheets(photos, folder / f"folhas-{number}", title="olheiro", ordered=False):
            parts += [TextPart(text), ImagePart(sheet)]
        listing = "\n".join(f"LUTA {n}: {a:.0f} a {b:.0f} s" for n, (a, b) in enumerate(group, 1))
        asks.append([*parts, TextPart(f"{who}\n\nLutas:\n{listing}".strip())])
    progress(0.5, "O olheiro está revendo as lutas de perto...")
    ask = lambda parts: get_provider(settings).generate_plan(SCOUT_PROMPT, parts, SCOUT_SCHEMA, SCOUT_JSON)
    notes, uses = [], []
    with ThreadPoolExecutor(3) as pool:
        for group, (result, usage) in zip(groups, pool.map(ask, asks)):
            usage_ledger.record(usage)
            uses.append(usage.text)
            notes += _clean(result.get("lutas", []), group)
    return sorted(notes, key=lambda n: n["start"]), " + ".join(uses)


def _clean(raw: list, group: list[tuple[float, float]]) -> list[dict]:
    notes = []
    for item in raw:
        try:
            index = int(item["luta"]) - 1
            if index < 0:
                continue
            a, b = group[index]
            inside = lambda key: sorted(float(t) for t in item.get(key) or [] if a - 1 <= float(t) <= b + 1)
            rule = [{"de": max(a, float(d["de"])), "ate": min(b, float(d["ate"])), "nota": str(d.get("nota") or "")[:20],
                     "maxima": bool(d.get("maxima"))}
                    for d in item.get("dominio") or []]
            died = float(item.get("morreu") or 0)
            notes.append({"start": a, "end": b, "quedas": inside("quedas"), "finalizacoes": inside("finalizacoes"),
                          "dominio": [d for d in rule if d["ate"] - d["de"] >= 3], "apanhou": inside("apanhou"), "morreu": died if a <= died <= b + 1 else 0,
                          "boss": bool(item.get("boss")), "o_que": str(item.get("o_que", ""))[:200]})
        except (KeyError, IndexError, TypeError, ValueError):
            continue
    return notes


def _split(chain: list[tuple]) -> list[list[tuple]]:
    """Hordas emendam uma luta na outra: sequência de mais de LONGEST s é quebrada na maior pausa que tiver."""
    ends = [max(m[1] for m in chain[:i + 1]) for i in range(len(chain))]
    if len(chain) < 2 or ends[-1] - chain[0][0] <= LONGEST:
        return [chain]
    at = max(range(1, len(chain)), key=lambda i: chain[i][0] - ends[i - 1])
    return [chain] if chain[at][0] - ends[at - 1] < 0.5 else _split(chain[:at]) + _split(chain[at:])


def sequences(notes: list[dict]) -> list[dict]:
    """As melhores sequências, com a nota do PC: cada queda vale 1, finalização de cinema 2, cada 10 s de domínio 1, nota
    máxima do jogo 3; cada golpe sofrido tira 1. Em sequência longa vale a densidade (pontos por 45 s), senão minutos
    mornos ganhariam de 30 s perfeitos. Acontecimentos a menos de 8 s um do outro são a mesma sequência, que entra
    inteira. A morte do jogador fecha a sequência antes dela. "forca" 3 é o melhor quarto da live (e 4 pontos ou mais)."""
    marks = []
    for n in notes:
        if n["boss"]:
            continue
        end = n["morreu"] - 2 if n["morreu"] else float("inf")
        marks += [(t - 4, t + 2, "quedas", 1) for t in n["quedas"] if t < end]
        marks += [(t - 4, t + 2, "finalizacoes", 1) for t in n["finalizacoes"] if t < end]
        marks += [(d["de"] - 1, min(end, d["ate"] + 1), "dominio", d) for d in n["dominio"] if d["de"] < end]
    hits = [t for n in notes for t in n["apanhou"]]
    chains: list[list[tuple]] = []
    for mark in sorted(marks, key=lambda m: m[0]):
        if not chains or mark[0] - max(m[1] for m in chains[-1]) > 8:
            chains.append([])
        chains[-1].append(mark)
    groups = []
    for chain in (part for chain in chains for part in _split(chain)):
        g = {"start": chain[0][0], "end": max(m[1] for m in chain), "quedas": 0, "finalizacoes": 0, "dominio": 0.0,
             "nota": "", "maxima": False}
        for _, _, kind, what in chain:
            if kind == "dominio":
                g["dominio"] += what["ate"] - what["de"]
                if what["nota"] and (what.get("maxima") or not g["maxima"]):
                    g["nota"], g["maxima"] = what["nota"], g["maxima"] or bool(what.get("maxima"))
            else:
                g[kind] += 1
        groups.append(g)
    for g in groups:
        g["start"] = max(0.0, g["start"])
        g["apanhou"] = sum(g["start"] <= t <= g["end"] for t in hits)
        points = g["quedas"] + 2 * g["finalizacoes"] + g["dominio"] / 10 + 3 * g["maxima"] - g["apanhou"]
        g["pontos"] = round(points * min(1.0, 45 / (g["end"] - g["start"])), 1)
        g["o_que"] = " / ".join(n["o_que"] for n in notes if n["start"] < g["end"] and g["start"] < n["end"])[:300]
    ranking = sorted((g["pontos"] for g in groups), reverse=True)
    best = max(4.0, ranking[max(0, round(len(ranking) / 4) - 1)]) if ranking else 4.0
    for g in groups:
        g["forca"] = 3 if g["pontos"] >= best else 2 if g["pontos"] >= 2 else 1
    return groups


def enabled() -> bool:
    """Ligado na assinatura do Claude. Com chave de API cada live custaria uns US$ 0,60 a 1,50: só com PAJAU_OLHEIRO=1."""
    return env_flag("PAJAU_OLHEIRO", load_ai_settings().provider == "claude-code")


def saved(live: Path) -> list[dict] | None:
    """As anotações guardadas desta live, ou None se o olheiro ainda não passou."""
    try:
        data = json.loads((live / "olheiro.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data.get("lutas") if data.get("versao") == VERSION else None


def save(live: Path, notes: list[dict], usage: str) -> None:
    (live / "olheiro.json").write_text(json.dumps({"versao": VERSION, "uso": usage, "lutas": notes}, ensure_ascii=False,
                                                  indent=1), encoding="utf-8")


def describe(seq: dict) -> str:
    """A sequência em uma linha, para quem escolhe e quem monta."""
    plural = lambda n, one, many: f"{n} {one if n == 1 else many}"
    facts = [plural(seq["quedas"], "inimigo derrotado", "inimigos derrotados")] * bool(seq["quedas"])
    facts += [plural(seq["finalizacoes"], "finalização de cinema", "finalizações de cinema")] * bool(seq["finalizacoes"])
    facts += [f"{seq['dominio']:.0f} s atacando sem parar"] * (seq["dominio"] >= 5)
    facts += [f"nota do jogo {seq['nota']}{' (máxima)' if seq['maxima'] else ''}"] * bool(seq["nota"])
    # "Sem apanhar" quem diz é a barra de vida, medida pelo PC: numa foto por segundo a IA deixa passar golpe.
    facts += [f"apanhou {seq['apanhou']}x"] * bool(seq["apanhou"])
    return f"t={seq['start']:.0f} a {seq['end']:.0f}: {', '.join(facts)}. {seq['o_que']}"


def strengthen(segments: list[dict], found: list[dict]) -> list[dict]:
    """Garantia do PC: trecho escolhido que encosta numa sequência de força 3 vale 3 e a contém inteira. Dois trechos
    que assim passam a se cobrir viram um só."""
    result = []
    for s in segments:
        s = dict(s)
        if s.get("usar") and not s.get("cena") and s.get("luta") != "boss":
            for q in (q for q in found if q["forca"] == 3):
                shared = min(float(s["end"]), q["end"]) - max(float(s["start"]), q["start"])
                if shared >= 0.4 * (q["end"] - q["start"]):
                    s.update(start=min(float(s["start"]), q["start"]), end=max(float(s["end"]), q["end"]), forca=3)
        last = next((r for r in reversed(result) if r.get("usar")), None)
        if s.get("usar") and last and not s.get("cena") and not last.get("cena") \
                and s.get("short", 0) == last.get("short", 0) and float(s["start"]) < float(last["end"]) \
                and float(last["start"]) < float(s["end"]):
            last.update(start=min(float(last["start"]), float(s["start"])), end=max(float(last["end"]), float(s["end"])),
                        forca=max(int(last.get("forca") or 2), int(s.get("forca") or 2)))
            continue
        result.append(s)
    return result
