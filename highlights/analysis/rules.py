"""As regras do pedido que valem à força, medidas no próprio vídeo e não só "vistas" pela IA.

- Golpes sofridos e mortes: pela barra de vida do jogador (analysis/health.py), se o pedido proibir.
- Surra (vários golpes seguidos ou muita vida perdida de uma vez): sempre, menos se a pessoa quer mostrar derrotas.
- Telas pretas: só carregamento (tela preta longa). Escuro no meio da luta é o golpe especial e fica inteiro.
- Imagem parada (ponto de save, menu, personagem esperando): sempre, menos quando alguém está falando.
O que é proibido vai para a IA escolher melhor e, depois dela, é cortado do plano de qualquer jeito.
O vídeo pode ficar mais curto, mas não desobedece.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path

import numpy as np

from . import health

# Quanto tirar em volta de cada evento, em segundos (antes, depois).
# Tela preta NÃO é parte morta por padrão: no meio da luta é o golpe especial (o issen escurece de 0,5 a 2 s, com o brilho
# no peito do personagem) e é o momento mais bonito. Só sai a de carregamento, que é longa.
LOADING = 4.0
SCAN_LEAD = 20.0  # mede 20 s antes de cada trecho: a morte logo antes do começo também conta (Short de 07/12)
RESPAWN = 15.0  # escuro até 15 s depois de uma morte é a volta ao ponto de partida: sai como carregamento
LEAD, AFTER = 1.0, 3.0  # em volta do escuro: a tela cinza que anuncia o golpe e, depois, o corte e o resultado
MARGIN = {"golpe sofrido": (0.8, 1.2), "morte": (5.0, 12.0), "tela preta": (0.15, 0.15), "parado": (0.0, 0.0)}
# Quanto a imagem muda em 0,25 s, em relação ao brilho dela. Medido: save 0,01 a 0,03; andar ou lutar, de 0,08 para cima.
STILL, STILL_SECONDS, STILL_FPS = 0.04, 2.5, 4

# Surra: 3 golpes, ou 45% da vida, em 8 s.
BEATING_SECONDS, BEATING_HITS, BEATING_LOSS = 8.0, 3, 0.45

MIN_PIECE = 3.0
BAR_VERSION = 2

_DAMAGE = r"(\bdano|golpes? sofrid|sofr\w* (golpe|dano)|apanh|(tom|lev|receb)\w* (\w+ )?(golpe|dano|porrada|hit)|" \
          r"perd\w* (\w+ )?vida|vida baixa)"
_HEAVY = r"((tom|lev|receb|perd|sofr)\w* (muit|bastante|tanto|demais)|apanh\w* (muito|demais|feio))"
_DEATH = r"(\bmort|\bmorr|game over)"
_NEGATION = r"(\bsem\b|\bnao\b|\bnunca\b|\bnada de\b|\bevit|\bignor|\bexceto\b|\btir[ae]|\bfora\b|\bmenos\b)"


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", (text or "").lower()) if unicodedata.category(c) != "Mn")


def wanted(avoid: str, request: str = "") -> set[str]:
    """O que a pessoa proibiu: tudo no "Ignorar" e, no pedido livre, só as frases com negação ("sem", "não")."""
    avoid, rules = _plain(avoid), set()
    clauses = [c for c in re.split(r"[.;\n!?]", _plain(request)) if re.search(_NEGATION, c)]
    for name, pattern in (("golpe sofrido", _DAMAGE), ("morte", _DEATH)):
        if re.search(pattern, avoid) and not (name == "golpe sofrido" and re.search(_HEAVY, avoid)):
            rules.add(name)
        # Na frase com negação, a proibição precisa vir depois dela ("sem tomar dano", não "morri, mas sem querer").
        for clause in clauses:
            negation = re.search(_NEGATION, clause)
            if name == "golpe sofrido" and re.search(_HEAVY, clause):
                continue  # "corta onde tomo MUITO dano": um golpe solto pode ficar; a surra já sai sempre
            if negation and re.search(pattern, clause[negation.start():]):
                rules.add(name)
    return rules


def asks_for_black(request: str) -> bool:
    """O pedido QUER a tela preta ("termina na ultimate em que a tela fica preta")? Então ela não é cortada."""
    dark = r"(tela\w* (\w+ ){0,3}(preta|escura|escurec)|escurec\w* (\w+ ){0,2}tela)"
    for clause in re.split(r"[.;,\n!?]", _plain(request)):
        found = re.search(dark, clause)
        if found and not re.search(_NEGATION, clause[:found.start()]):
            return True
    return False


def live_folder(output: Path) -> Path:
    return output.parent.parent if output.parent.name == "cortes" else output


def find_bar(video: str | Path, live: Path, windows: list[tuple[float, float]], notes: list[str]) -> dict | None:
    """Onde fica a barra de vida. A IA olha até 2 fotos (só na primeira vez); o PC acha a barra certa em volta e guarda."""
    cache = live / "barra.json"
    try:
        known = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = None
    if known is not None and (known.get("v") == BAR_VERSION or not known.get("w")):
        return known if known.get("w") else None
    from ..ai.hud import locate_bar
    longest = sorted(windows, key=lambda w: w[0] - w[1])
    times = [a + (b - a) * part for a, b in longest[:3] for part in (0.5, 0.25, 0.75)]
    spans = [((a + b) / 2 - min(60, (b - a) / 2), (a + b) / 2 + min(60, (b - a) / 2)) for a, b in longest[:2]]
    box = None
    if known:  # guardada por uma versão que podia confundir vida com vigor: corrige aqui mesmo, sem IA
        box = health.life_bar(video, times, known, spans) or known
    for moment in times[:2] if not known else []:
        frame = live / "barra.jpg"
        subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-y", "-v", "error", "-ss", f"{moment:.2f}", "-i",
                        str(video), "-frames:v", "1", "-vf", "scale=1280:-2", "-q:v", "3", str(frame)], check=True)
        rough, usage = locate_bar(frame)
        notes.append(f"Barra de vida: {usage}")
        if rough:
            box = health.life_bar(video, times, rough, spans) or rough
            break
    cache.write_text(json.dumps({**box, "v": BAR_VERSION} if box else {}), encoding="utf-8")
    return box


def still(frames: np.ndarray, start: float) -> list[dict]:
    """Intervalos em que a imagem quase não muda. `frames`: quadros pequenos em cinza, STILL_FPS por segundo."""
    if len(frames) < STILL_FPS:
        return []
    frames = frames.astype(np.float32)
    light = frames[1:].mean(axis=(1, 2))
    change = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2)) / (light + 4)
    change[light < 3] = 1.0  # tela preta tem regra própria
    smooth = np.convolve(np.pad(change, 1, mode="edge"), np.ones(3) / 3, mode="valid")
    found, since = [], None
    for index, quiet in enumerate([*(smooth < STILL), False]):
        if quiet and since is None:
            since = index
        elif not quiet and since is not None:
            if (index - since) / STILL_FPS >= STILL_SECONDS:
                found.append({"tipo": "parado", "em": round(start + since / STILL_FPS, 2),
                              "ate": round(start + index / STILL_FPS, 2)})
            since = None
    return found


def scan(video: str | Path, start: float, end: float, box: dict | None) -> list[dict]:
    """Golpes, mortes, telas pretas e imagem parada de um trecho, numa passada só pelo vídeo."""
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    base = [ffmpeg, "-v", "info", "-nostats", "-ss", f"{max(0.0, start):.2f}", "-t", f"{end - start:.2f}", "-i",
            str(video), "-an"]
    black = "fps=10,scale=160:-2,blackdetect=d=0.4:pix_th=0.08"
    small = f"fps={STILL_FPS},scale=96:54:flags=area"
    with tempfile.TemporaryDirectory(prefix="pajau-") as folder:
        motion = Path(folder) / "movimento.raw"
        graph = f"[0:v]split={3 if box else 2}[b][c]{'[a]' if box else ''};[b]{black}[blk];[c]{small}[mov]"
        command = base + ["-filter_complex", graph + (f";[a]{health.crop_filter(box)}[bar]" if box else "")]
        if box:
            command += ["-map", "[bar]", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
        command += ["-map", "[blk]", "-f", "null", "-", "-map", "[mov]", "-f", "rawvideo", "-pix_fmt", "gray", "-y", str(motion)]
        run = subprocess.run(command, capture_output=True)
        gray = np.frombuffer(motion.read_bytes() if motion.exists() else b"", np.uint8)
    found = still(gray[: len(gray) // (96 * 54) * (96 * 54)].reshape(-1, 54, 96), start)
    if box:
        size = health.SAMPLE_W * health.SAMPLE_H * 3
        raw = run.stdout[: len(run.stdout) // size * size]
        frames = np.frombuffer(raw, np.uint8).reshape(-1, health.SAMPLE_H, health.SAMPLE_W, 3)
        series = health.fill_series(frames, start)
        measured = health.events(series)
        # Quanto do trecho a barra ficou visível: sem isso, "nenhum golpe" pode ser só "não deu para ver".
        found.append({"tipo": "visivel", "em": start, "fracao": float(np.mean([f > 0.02 for _, f in series] or [0]))})
        found += [{"tipo": "golpe sofrido", "em": t, "perda": loss}
                  for t, loss in zip(measured["golpes"], measured["perdas"])]
        found += [{"tipo": "morte", "em": t} for t in measured["mortes"]]
    for line in run.stderr.decode("utf-8", "replace").splitlines():
        match = re.search(r"black_start:([\d.]+).*?black_end:([\d.]+)", line)
        if match:
            found.append({"tipo": "tela preta", "em": round(start + float(match[1]), 2),
                          "ate": round(start + float(match[2]), 2)})
    return sorted(found, key=lambda e: e["em"])


def measure(output: Path, video: str | Path, windows: list[tuple[float, float]], rules: set[str],
            progress=lambda done, total: None, keep_black: bool = False,
            speech: list[float] = ()) -> tuple[list[tuple[float, float, str]], list[str]]:
    """Intervalos proibidos nos trechos candidatos + avisos. O que já foi medido nesta live é reaproveitado.
    speech: segundos em que começa uma fala (conversa com a imagem parada não é parte morta)."""
    live, notes = live_folder(output), []
    box, asked = None, bool(rules & {"golpe sofrido", "morte"})
    try:  # sempre procura (uma vez por live): é o que permite dizer "sem tomar dano" quando for verdade
        box = find_bar(video, live, windows, notes)
    except Exception as error:
        from ..log import problem
        problem("barra de vida", error, pasta=live.name)
        if asked:
            notes.append(f"⚠️ Não consegui procurar a barra de vida ({error}).")
    if asked:
        if not box:
            notes.append("⚠️ Não achei a barra de vida neste jogo: golpes e mortes foram evitados só pela IA, confira.")
    cache = live / "eventos.json"
    try:
        known = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}
    events: list[dict] = []
    for number, (start, end) in enumerate(windows):
        progress(number, len(windows))
        key = _key(start, end, bool(box))
        if key not in known:
            known[key] = scan(video, max(0.0, start - SCAN_LEAD), end, box)
        events += known[key]
    cache.write_text(json.dumps(known, ensure_ascii=False), encoding="utf-8")
    if keep_black:
        events = [event for event in events if event["tipo"] != "tela preta"]
    quiet = [e for e in events if e["tipo"] == "parado"]
    # Vídeo quase todo parado (conversa, tabuleiro, tutorial) é assim mesmo: ali isso não é defeito.
    usual = sum(e["ate"] - e["em"] for e in quiet) > 0.35 * sum(b - a for a, b in windows)
    events = [e for e in events if e["tipo"] != "parado" or
              not (usual or any(e["em"] - 3 <= t <= e["ate"] for t in speech))]
    return forbidden(events, rules, _deaths(known)), notes


def _key(start: float, end: float, bar: bool) -> str:
    """v6: com os 20 s antes do trecho. v5: a barra certa, e quanto cada golpe tirou."""
    return f"v6-{start:.1f}-{end:.1f}-{'vida' if bar else 'sem'}"


def feats(output: Path, windows: list[tuple[float, float]]) -> dict[str, bool | None]:
    """O que a medição diz dos trechos INTEIROS da gravação (a luta toda, não a montagem): sem dano? sem morte?
    None quando não dá para afirmar (sem barra, ou barra escondida por mais de 30% do tempo)."""
    try:
        known = json.loads((live_folder(output) / "eventos.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}
    events: list[dict] = []
    for start, end in windows:
        found = known.get(_key(start, end, True))
        if found is None:
            return {"sem tomar dano": None, "sem morrer": None}
        events += [e for e in found if e["tipo"] == "visivel" or start <= e["em"] <= end]  # só o que é do trecho
    kinds = {event["tipo"] for event in events}
    seen = bool(windows) and all(e["fracao"] >= 0.7 for e in events if e["tipo"] == "visivel")
    return {"sem tomar dano": False if kinds & {"golpe sofrido", "morte"} else True if seen else None,
            "sem morrer": False if "morte" in kinds else True if seen else None}


def beatings(events: list[dict]) -> list[tuple[float, float, str]]:
    """Onde o jogador apanha feio. Um golpe solto faz parte da luta e fica."""
    hits = sorted({(e["em"], float(e.get("perda", 0.0))) for e in events if e["tipo"] == "golpe sofrido"})
    found = []
    for first, (start, _) in enumerate(hits):
        close = [(t, loss) for t, loss in hits[first:] if t - start <= BEATING_SECONDS]
        if len(close) >= BEATING_HITS or sum(loss for _, loss in close) >= BEATING_LOSS:
            found.append((start - MARGIN["golpe sofrido"][0], close[-1][0] + MARGIN["golpe sofrido"][1], "surra"))
    return found


def in_action(black: dict, deaths: list[float]) -> bool:
    """Escuro no meio da luta (golpe especial), e não carregamento nem a volta depois de morrer."""
    return black["ate"] - black["em"] < LOADING and not any(0 <= black["em"] - d <= RESPAWN for d in deaths)


def _deaths(known: dict) -> list[float]:
    """As mortes medidas em qualquer pedaço da live (o escuro da volta pode cair noutro pedaço)."""
    return sorted({e["em"] for events in known.values() for e in events if e["tipo"] == "morte"})


def forbidden(events: list[dict], rules: set[str], deaths: list[float] | None = None) -> list[tuple[float, float, str]]:
    """Intervalos proibidos (com folga em volta), já juntando os que se encostam."""
    deaths = [e["em"] for e in events if e["tipo"] == "morte"] if deaths is None else deaths
    ranges = []
    for event in events:
        if event["tipo"] not in ("tela preta", "parado") and event["tipo"] not in rules:
            continue
        if event["tipo"] == "tela preta" and in_action(event, deaths):
            continue
        before, after = MARGIN[event["tipo"]]
        ranges.append((event["em"] - before, event.get("ate", event["em"]) + after, event["tipo"]))
    if "surra" in rules:
        ranges += beatings(events)
    if "tela de morte" in rules:
        ranges += death_screens(events)
    merged: list[tuple[float, float, str]] = []
    for low, high, kind in sorted(ranges):
        if merged and low <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], high), merged[-1][2])
        else:
            merged.append((low, high, kind))
    return merged


def death_screens(events: list[dict]) -> list[tuple[float, float, str]]:
    """Da queda até o jogador voltar ("Você morreu", o escuro e a volta): tempo morto, sai menos quando o pedido quer
    mostrar derrotas. O golpe que mata fica (é a história); a tela depois dele, não."""
    found = []
    for death in (e["em"] for e in events if e["tipo"] == "morte"):
        back = [e["ate"] for e in events if e["tipo"] == "tela preta" and 0 <= e["em"] - death <= RESPAWN]
        found.append((death + 1.0, (min(back) + 0.3) if back else death + MARGIN["morte"][1], "tela de morte"))
    return found


def blacks(output: Path) -> list[tuple[float, float]]:
    """Os escuros no meio da luta medidos na live (golpe especial, flash): os que ficam no vídeo."""
    try:
        known = json.loads((live_folder(output) / "eventos.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    deaths = _deaths(known)
    return sorted({(e["em"], e["ate"]) for events in known.values() for e in events
                   if e["tipo"] == "tela preta" and in_action(e, deaths)})


def whole_blacks(items: list[dict], dark: list[tuple[float, float]], ranges: list[tuple[float, float, str]],
                 removed: list[dict] = ()) -> list[dict]:
    """Nenhum trecho começa ou acaba no meio (ou perto) de um escuro: o golpe especial entra inteiro, com a tela que o
    anuncia e o resultado depois. Sem invadir o que foi proibido ou tirado, nem repetir imagem de outro trecho. Se um
    corte (menu aberto, por exemplo) fica entre o trecho e o golpe, o golpe entra num pedaço logo depois do corte."""
    walls = [(a, b) for a, b, _ in ranges] + [(float(r["de"]), float(r["ate"])) for r in removed]
    out, extra = [dict(item) for item in items], []
    for index, item in enumerate(out):
        start, end, wanted = item["start"], item["end"], None
        for low, high in dark:
            if low - 0.3 < start < high + 2.0:
                start = min(start, low - LEAD)
            if low - 2.0 < end < high + 0.3:
                end, wanted = max(end, high + AFTER), (low, high)
        others = [(o["start"], o["end"]) for i, o in enumerate(out) if i != index] + [(e["start"], e["end"]) for _, e in extra]
        for a, b in walls + others:
            if a < item["start"] and b > start:
                start = max(start, min(b, item["start"]))
            if b > item["end"] and a < end:
                end = min(end, max(a, item["end"]))
        if wanted and end < wanted[1]:  # parou num corte antes do golpe: o golpe vem num pedaço depois dele
            after = max([b for a, b in walls if a <= end + 0.05 and b > end] or [end])
            piece = (after, wanted[1] + AFTER)
            if piece[1] - piece[0] >= 1.5 and not any(a < piece[1] and b > piece[0] for a, b in walls + others):
                extra.append((index, {**item, "start": round(piece[0], 2), "end": round(piece[1], 2), "transition": "corte"}))
        item["start"], item["end"] = round(max(0.0, start), 2), round(end, 2)
    for at, piece in sorted(extra, key=lambda e: -e[0]):  # cada pedaço novo entra logo depois do trecho de onde saiu
        out.insert(at + 1, piece)
    return out


def spare_blacks(dead: list[tuple[float, float]], dark: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Tira das partes mortas o escuro do golpe (com um pouco antes e o golpe depois). O resto continua saindo."""
    for low, high in dark:
        keep = (low - LEAD, high + AFTER)
        dead = [part for a, b in dead for part in ((a, min(b, keep[0])), (max(a, keep[1]), b)) if part[1] - part[0] >= 1.5]
    return dead


def enforce(items: list[dict], ranges: list[tuple[float, float, str]]) -> tuple[list[dict], list[dict]]:
    """Tira os intervalos proibidos dos trechos, dividindo em pedaços limpos de pelo menos 3 s."""
    clean, removed = [], []
    for item in items:
        pieces = [(item["start"], item["end"])]
        for low, high, kind in ranges:
            if high <= item["start"] or low >= item["end"]:
                continue
            removed.append({"tipo": kind, "de": round(max(low, item["start"]), 2), "ate": round(min(high, item["end"]), 2)})
            pieces = [part for a, b in pieces for part in ((a, min(b, low)), (max(a, high), b)) if part[1] > part[0]]
        pieces = [(a, b) for a, b in pieces if b - a >= MIN_PIECE]
        for number, (a, b) in enumerate(pieces):
            clean.append({**item, "start": round(a, 2), "end": round(b, 2),
                          **({} if number == 0 else {"transition": "corte"})})
    return clean, removed
