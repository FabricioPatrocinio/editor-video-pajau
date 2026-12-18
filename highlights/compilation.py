"""Vídeo com várias lives (#57): todos os bosses, a melhor luta de cada.

Usa os índices que as lives já têm (mapa.json): nada de olhar as fotos de novo. Uma chamada pequena, só de texto, junta
as lutas por boss (a mesma luta pode ter nomes diferentes em cada live). O PC escolhe a melhor tentativa vencida de cada
boss pela barra de vida: menos golpes sofridos, depois a mais curta. A pessoa confere e troca antes de montar.

Cada trecho guarda de qual gravação veio ("source"). Trecho sem isso usa a gravação do projeto, como sempre.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .ai import usage as usage_ledger
from .ai.config import load_ai_settings
from .ai.providers import TextPart, get_provider

ENCOUNTER, VICTORY = 30.0, 20.0  # o fim da cena do encontro e o começo da vitória, como no vídeo de uma live só
GROUPS = "grupos.json"

GROUP_PROMPT = """\
Você organiza as lutas de boss de várias lives do mesmo jogo, para um vídeo com todos os bosses. Recebe os trechos do
índice de cada live (id, live, início e fim em segundos, e o que acontece), escritos por quem viu as fotos.
- Junte por boss. O mesmo boss pode aparecer com nomes diferentes ou sem nome ("boss 1", "demônio vermelho"): junte quando
  a descrição deixa claro que é o mesmo. Na dúvida, separe. "nome": o nome mais completo que aparecer (como no jogo).
- "tentativas": cada trecho de LUTA contra esse boss. "venceu": true só se o trecho termina com o boss derrotado (vitória,
  barra do boss some, golpe final). Termina em morte do jogador ou não diz: false.
- "encontro": trechos de cutscene ou provocação ANTES da luta. "vitoria": a cena que fecha a luta vencida.
- Trecho que não é de boss (inimigos comuns, menus, caminhada) fica de fora. Use só os ids recebidos.
- "ordem": a ordem dos bosses no jogo, pela ordem das lives e dos horários.
"""
_IDS = {"type": "array", "items": {"type": "string"}}
GROUP_SCHEMA: dict = {"type": "object", "properties": {"bosses": {"type": "array", "items": {
    "type": "object", "properties": {
        "nome": {"type": "string"}, "ordem": {"type": "integer"}, "encontro": _IDS, "vitoria": _IDS,
        "tentativas": {"type": "array", "items": {"type": "object", "properties": {
            "id": {"type": "string"}, "venceu": {"type": "boolean"}}, "required": ["id", "venceu"], "additionalProperties": False}}},
    "required": ["nome", "ordem", "encontro", "vitoria", "tentativas"], "additionalProperties": False}}},
    "required": ["bosses"], "additionalProperties": False}
GROUP_JSON = ('Responda só com JSON: {"bosses": [{"nome": "Benkei", "ordem": 1, "encontro": ["1-3"], "vitoria": ["1-5"], '
              '"tentativas": [{"id": "1-4", "venceu": true}]}]}')

PUBLICATION_PROMPT = """\
Você escreve a publicação de um vídeo longo de jogo que junta a melhor luta de cada boss, de várias lives, em português do
Brasil. Recebe o jogo, os bosses em ordem com o que acontece em cada luta escolhida, e os feitos comprovados.
- "titles": 3 títulos diferentes, até 70 caracteres, com o nome do jogo. Esse formato ("todos os bosses") é muito buscado:
  diga isso de um jeito que chame o clique, sem mentir.
- "description": 2 a 4 frases. A primeira prende. Convide a comentar e a acompanhar as lives. Sem capítulos nem horários.
- "hashtags": 3 a 6, começando com #.
- Feitos ("sem tomar dano", "sem morrer", "no damage", "de primeira") só se estiverem em "feitos comprovados".
"""
PUBLICATION_SCHEMA: dict = {"type": "object", "properties": {
    "titles": {"type": "array", "items": {"type": "string"}}, "description": {"type": "string"},
    "hashtags": {"type": "array", "items": {"type": "string"}}}, "required": ["titles", "description", "hashtags"],
    "additionalProperties": False}
PUBLICATION_JSON = 'Responda só com JSON: {"titles": ["...", "...", "..."], "description": "...", "hashtags": ["#..."]}'


def _project(live: Path) -> dict:
    return json.loads((live / "project.json").read_text(encoding="utf-8"))


def fights(lives: list[Path]) -> list[dict]:
    """Os trechos do índice de cada live que podem ser de boss, com um id "live-trecho"."""
    found = []
    for number, live in enumerate(lives, 1):
        segments = json.loads((live / "mapa.json").read_text(encoding="utf-8")).get("segmentos") or []
        for index, s in enumerate(sorted(segments, key=lambda s: float(s["start"]))):
            text = str(s.get("descricao") or "")
            if s.get("luta") == "comum" or not (s.get("luta") == "boss" or s.get("cena") in ("encontro", "vitoria")
                                                 or "boss" in text.lower() or "chefe" in text.lower() or "cutscene" in text.lower()):
                continue
            found.append({"id": f"{number}-{index}", "live": live.name, "start": float(s["start"]), "end": float(s["end"]),
                          "descricao": text[:300], "cena": s.get("cena") or ""})
    return found


def group(found: list[dict], game: str) -> tuple[list[dict], str]:
    """Os bosses, em ordem, com os ids das tentativas (e se venceu), do encontro e da vitória."""
    settings = load_ai_settings()
    usage_ledger.ensure_budget(settings.daily_limit_usd)
    rows = [{k: f[k] for k in ("id", "live", "start", "end", "descricao")} for f in found]
    result, usage = get_provider(settings).generate_plan(
        GROUP_PROMPT, [TextPart(f"Jogo: {game or 'não informado'}\nLives em ordem: {sorted({f['live'] for f in found})}\n"
                                f"Trechos:\n{json.dumps(rows, ensure_ascii=False)}")], GROUP_SCHEMA, GROUP_JSON)
    usage_ledger.record(usage)
    known, used, bosses = {f["id"] for f in found}, set(), []
    for raw in sorted(result.get("bosses") or [], key=lambda b: int(b.get("ordem") or 0)):
        pick = lambda ids: [i for i in ids if i in known and i not in used]
        tries = [{"id": t["id"], "venceu": bool(t.get("venceu"))} for t in raw.get("tentativas") or []
                 if t.get("id") in known and t["id"] not in used]
        used |= {t["id"] for t in tries}
        meet, win = pick(raw.get("encontro") or []), pick(raw.get("vitoria") or [])
        used |= set(meet) | set(win)
        if tries:
            bosses.append({"nome": " ".join(str(raw.get("nome") or "").split())[:60] or f"Boss {len(bosses) + 1}",
                           "tentativas": tries, "encontro": meet, "vitoria": win})
    return bosses, usage.text


def hits(live: Path, start: float, end: float) -> int | None:
    """Golpes sofridos na luta, pela barra de vida (guardado na live). None se o jogo não tem barra que dê para ler."""
    from .analysis import rules
    ranges, notes = rules.measure(live, _project(live)["video_path"], [(start, end)], {"golpe sofrido"})
    if any("barra de vida" in n for n in notes):
        return None
    return sum(1 for a, b, kind in ranges if kind == "golpe sofrido")


def choose(bosses: list[dict], found: list[dict], measure=hits, lives: dict[str, Path] | None = None) -> list[dict]:
    """Em cada tentativa: duração e golpes sofridos. A escolhida é a vencida com menos golpes, depois a mais curta."""
    by_id = {f["id"]: f for f in found}
    for boss in bosses:
        for attempt in boss["tentativas"]:
            fight = by_id[attempt["id"]]
            attempt.update(live=fight["live"], start=fight["start"], end=fight["end"], descricao=fight["descricao"],
                           segundos=round(fight["end"] - fight["start"]))
            try:
                attempt["golpes"] = measure((lives or {}).get(fight["live"], Path(fight["live"])), fight["start"], fight["end"]) \
                    if attempt["venceu"] else None
            except Exception:
                attempt["golpes"] = None
        won = [a for a in boss["tentativas"] if a["venceu"]]
        best = min(won, key=lambda a: (a["golpes"] if a["golpes"] is not None else 10 ** 6, a["segundos"]), default=None)
        boss["escolhida"] = best["id"] if best else ""
        boss["incluir"] = bool(best)
    return bosses


def folder_for(lives: list[Path], output_dir: Path) -> Path:
    key = hashlib.sha1("|".join(sorted(l.name for l in lives)).encode()).hexdigest()[:10]
    return output_dir / f"varias-lives-{key}"


def prepare(lives: list[Path], game: str, output_dir: Path, progress=lambda f, t: None) -> Path:
    """A pasta do vídeo com as lutas já agrupadas e a melhor de cada boss marcada (grupos.json), para conferir."""
    missing = [l.name for l in lives if not (l / "mapa.json").exists()]
    if missing:
        raise RuntimeError("Estas lives ainda não têm índice: abra cada uma e faça um vídeo antes.")
    found = fights(lives)
    if not found:
        raise RuntimeError("Não achei lutas de boss nos índices dessas lives.")
    progress(0.1, "A IA está juntando as lutas por boss…")
    bosses, usage = group(found, game)
    if not bosses:
        raise RuntimeError("A IA não achou lutas de boss nessas lives.")
    named = {l.name: l for l in lives}
    total = sum(len(b["tentativas"]) for b in bosses)
    done = [0]

    def measured(live: Path, start: float, end: float) -> int | None:
        done[0] += 1
        progress(0.2 + 0.75 * done[0] / max(1, total), f"Medindo os golpes sofridos: luta {done[0]} de {total}")
        return hits(live, start, end)
    bosses = choose(bosses, found, measured, named)
    folder = folder_for(lives, output_dir)
    folder.mkdir(parents=True, exist_ok=True)
    first = _project(lives[0])
    (folder / "project.json").write_text(json.dumps({**first, "varias_lives": [l.name for l in lives]}, ensure_ascii=False,
                                                    indent=1), encoding="utf-8")
    (folder / GROUPS).write_text(json.dumps({"jogo": game, "lives": [l.name for l in lives], "trechos": found,
                                             "bosses": bosses, "uso": usage}, ensure_ascii=False, indent=1), encoding="utf-8")
    return folder


def check(lives: list[Path], seconds: float) -> list[str]:
    """Avisos antes de montar: gravação que sumiu do PC e o espaço que o vídeo vai ocupar."""
    notes, rate = [], []
    for live in lives:
        project = _project(live)
        video = Path(project["video_path"])
        if not video.exists():
            notes.append(f"⚠️ A gravação de {live.name} não está mais no PC ({video.name}): as lutas dela não entram.")
        elif project.get("duration"):
            rate.append(video.stat().st_size / float(project["duration"]))
    if rate and seconds:
        size = seconds * sum(rate) / len(rate) / 1024 ** 3
        notes.append(f"💾 O vídeo deve ocupar perto de {max(size, 0.1):.1f} GB.".replace(".", ",", 1).replace("GB,", "GB."))
    return notes


def items(data: dict, lives: dict[str, Path]) -> tuple[list[dict], list[dict]]:
    """Os trechos do vídeo (encontro, luta escolhida e vitória de cada boss) e as reservas (as outras vitórias)."""
    by_id = {f["id"]: f for f in data["trechos"]}
    source = lambda name: _project(lives[name])["video_path"]
    chosen, spare = [], []
    for boss in data["bosses"]:
        best = next((a for a in boss["tentativas"] if a["id"] == boss.get("escolhida")), None)
        if not boss.get("incluir") or not best or not Path(source(best["live"])).exists():
            continue
        base = {"accepted": True, "confidence": 1.0, "chapter": boss["nome"], "focus": 0.5}
        same = lambda ids: [by_id[i] for i in ids if by_id[i]["live"] == best["live"]]
        rows = []
        for scene in [s for s in same(boss["encontro"]) if s["end"] <= best["start"] + 1][-1:]:
            rows.append({**base, "id": scene["id"], "start": max(scene["start"], scene["end"] - ENCOUNTER), "end": scene["end"],
                         "kind": "encontro", "reason": f"Encontro com {boss['nome']}.", "cinematic": "encontro"})
        golpes = "sem golpe sofrido medido" if best["golpes"] == 0 else \
            f"{best['golpes']} golpe(s) sofrido(s)" if best["golpes"] is not None else "sem barra de vida para medir"
        rows.append({**base, "id": best["id"], "start": best["start"], "end": best["end"], "kind": "boss",
                     "reason": f"A melhor vitória contra {boss['nome']}: {golpes}, {best['segundos']} s."})
        for scene in [s for s in same(boss["vitoria"]) if s["start"] >= best["end"] - 1][:1]:
            rows.append({**base, "id": scene["id"], "start": scene["start"], "end": min(scene["end"], scene["start"] + VICTORY),
                         "kind": "vitoria", "reason": f"A vitória sobre {boss['nome']}.", "cinematic": "vitoria"})
        for number, row in enumerate(rows):
            row.update(source=source(best["live"]), transition="fade_preto" if number == 0 else "corte")
        chosen += rows
        for other in boss["tentativas"]:
            if other["venceu"] and other["id"] != best["id"] and Path(source(other["live"])).exists():
                spare.append({**base, "id": other["id"], "start": other["start"], "end": other["end"], "kind": "boss",
                              "source": source(other["live"]), "transition": "fade_preto",
                              "reason": f"Outra vitória contra {boss['nome']} ({other['live']}, {other['segundos']} s).",
                              "reserva": True})
    return chosen, spare


def proven(data: dict, chosen: list[dict], lives: dict[str, Path]) -> set[str]:
    """Feito só se for verdade em TODAS as lutas do vídeo."""
    from .analysis import rules
    fights_ = [i for i in chosen if i["kind"] == "boss"]
    if not fights_:
        return set()
    live_of = {f["id"]: f["live"] for f in data["trechos"]}
    found = [rules.feats(lives[live_of[i["id"]]], [(i["start"], i["end"])]) for i in fights_]
    return {name for name in ("sem tomar dano", "sem morrer") if all(f.get(name) for f in found)}


def publication(data: dict, chosen: list[dict], feats: set[str], channel: str = "", choice: str = "pt") -> tuple[dict, str]:
    """Títulos, descrição e hashtags, numa chamada só de texto."""
    from . import language
    from .honesty import clean_publication
    settings = load_ai_settings()
    usage_ledger.ensure_budget(settings.daily_limit_usd)
    bosses = [f"{i['chapter']}: {i['reason']}" for i in chosen if i["kind"] == "boss"]
    text = (f"Jogo: {data.get('jogo') or 'não informado'}\nBosses em ordem:\n" + "\n".join(bosses)
            + f"\nfeitos_comprovados: {', '.join(sorted(feats)) or 'nenhum'}" + (f"\n{channel}" if channel else ""))
    result, usage = get_provider(settings).generate_plan(language.prompt(PUBLICATION_PROMPT, choice), [TextPart(text)],
                                                         PUBLICATION_SCHEMA, PUBLICATION_JSON)
    usage_ledger.record(usage)
    pub = clean_publication({k: result.get(k) for k in ("titles", "description", "hashtags")},
                            f"{data.get('jogo') or 'Todos os bosses'}: todos os bosses", feats)
    if choice != "pt":
        pub["idioma"] = choice
    return pub, usage.text
