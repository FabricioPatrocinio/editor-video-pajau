"""Fluxo completo usado pela interface e pela CLI.

1. find_candidates: sinais locais (FFmpeg) -> candidatos + miniaturas (+ transcrição). Fica em cache por vídeo.
2. plan_with_ai:    IA escolhe, ordena e define transições. Pode ser refeito sem repetir o passo 1.
3. export_plan:     FFmpeg corta os trechos aprovados e junta com as transições.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import time
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import language
from .ai.config import env_int
from .ai.plan import Candidate, PlanItem, ReviewPlan, build_review_plan
from .analysis.transcribe import transcribe_windows, transcription_enabled
from .cli import analyze
from .log import problem
from .models import Cut

Progress = Callable[[float, str], None]


def _no_progress(fraction: float, text: str) -> None:
    print(text)


def candidate_pool_duration(target_duration: float) -> float:
    """A IA precisa de opções: o conjunto de candidatos é bem maior que o vídeo final."""
    return max(target_duration * 4, target_duration + 900)


def _fingerprint(path: Path) -> str:
    """Identifica o vídeo pelo conteúdo (nome + tamanho + começo e fim), não pela pasta onde está."""
    size = path.stat().st_size
    digest = hashlib.sha1(f"{path.name}:{size}".encode())
    with path.open("rb") as handle:
        digest.update(handle.read(1 << 20))
        handle.seek(max(0, size - (1 << 20)))
        digest.update(handle.read(1 << 20))
    return digest.hexdigest()


def analysis_dir(source: str, target_duration: float, ignore_intervals: list[list[float]]) -> Path:
    """Pasta da análise de um vídeo. O mesmo vídeo com as mesmas opções reaproveita tudo."""
    path = Path(source)
    key = json.dumps([
        _fingerprint(path) if path.exists() else source,
        candidate_pool_duration(target_duration),
        ignore_intervals,
        transcription_enabled(),
        env_int("PAJAU_MAX_CANDIDATES", 60),
    ])
    digest = hashlib.sha1(key.encode()).hexdigest()[:10]
    stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in path.stem)[:40] or "live"
    return Path("output") / f"{stem}-{digest}"


def load_candidates(output: Path) -> list[Candidate]:
    data = json.loads((output / "candidates.json").read_text(encoding="utf-8"))
    return [Candidate(**item) for item in data]


def find_candidates(
    source: str,
    target_duration: float,
    ignore_intervals: list[list[float]] | None = None,
    url: bool = False,
    progress: Progress = _no_progress,
) -> tuple[Path, list[Candidate]]:
    ignore_intervals = ignore_intervals or []
    output = analysis_dir(source, target_duration, ignore_intervals)
    if (output / "candidates.json").exists():
        progress(0.9, "Live já analisada antes: reaproveitando candidatos.")
        return output, load_candidates(output)

    args = argparse.Namespace(
        input=None if url else source, url=source if url else None, chat=None, manual=None,
        preset="highlights_10min", target_duration=candidate_pool_duration(target_duration),
        max_cuts=env_int("PAJAU_MAX_CANDIDATES", 60), aspect="16:9",
        cache=str(Path("cache") / output.name), output=str(output), review_only=True,
        ignore_intervals=ignore_intervals, progress=progress,
    )
    started = time.monotonic()
    analyze(args)

    project = json.loads((output / "project.json").read_text(encoding="utf-8"))
    candidates = [
        Candidate(
            id=f"evento-{index:02d}",
            start=float(cut["start"]),
            end=float(cut["end"]),
            score=float(cut["score"]),
            previews=list(cut.get("preview_paths") or []),
            signals={k: float(v) for k, v in (cut.get("contributions") or {}).items()},
        )
        for index, cut in enumerate(project["cuts"], 1)
    ]

    if candidates and transcription_enabled():
        progress(0.8, f"Transcrevendo {len(candidates)} trechos no seu computador...")
        texts = transcribe_windows(Path(args.cache) / "audio" / "mono.wav", [(c.start, c.end) for c in candidates])
        for candidate, text in zip(candidates, texts):
            candidate.transcript = text

    (output / "candidates.json").write_text(
        json.dumps([asdict(c) for c in candidates], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output / "analise.json").write_text(json.dumps({"segundos": round(time.monotonic() - started)}), encoding="utf-8")
    return output, candidates


def analysis_mode() -> str:
    """mapa (padrão): a IA olha a live inteira. picos: só os picos de áudio (mais rápido, menos preciso)."""
    return "picos" if os.getenv("PAJAU_MODO", "mapa").strip().lower() == "picos" else "mapa"


def _sound(path: Path, output: Path, duration: float):
    """O volume da live, segundo a segundo (o áudio fica em cache e a transcrição reaproveita)."""
    from .analysis.audio import audio_energy, extract_mono_audio
    wav = Path("cache") / output.name / "mono.wav"
    if not wav.exists():
        extract_mono_audio(path, wav)
    return audio_energy(wav, duration)


def _loud_photos(path: Path, output: Path, duration: float, near: list[float], sound=None,
                 progress: Progress = _no_progress) -> list[tuple[float, Path, str]]:
    """Fotos extras nos picos de som, marcadas "SOM ALTO" no mapa: o golpe, a morte ou o grito que caía entre duas
    fotos do mapa. Só acrescenta. `near`: os segundos que o mapa já tem foto. Fica em cache (picos.json)."""
    from .analysis.audio import loud_moments

    index = output / "picos.json"
    if index.exists():
        return [(t, Path(p), "SOM ALTO") for t, p in json.loads(index.read_text(encoding="utf-8"))]
    try:
        progress(0.03, "Medindo o som da live para achar os momentos de som alto...")
        moments = loud_moments(*(sound or _sound(path, output, duration)), most=min(150, int(duration / 60)))
        taken = sorted(near)
        import bisect
        def close(t):  # o mapa já tem foto ali
            i = bisect.bisect_left(taken, t)
            return any(abs(t - taken[j]) <= 1 for j in (i - 1, i) if 0 <= j < len(taken))
        from .analysis.frames import grab_frame
        photos = [(t, grab_frame(path, t, output / "picos" / f"{t:.0f}.jpg")) for t in sorted(moments) if not close(t)]
    except Exception as error:  # sem os picos o mapa ainda funciona, como antes
        problem("picos de som", error)
        return []
    index.write_text(json.dumps([(t, str(p)) for t, p in photos]), encoding="utf-8")
    return [(t, p, "SOM ALTO") for t, p in photos]


def _map_frames(path: Path, output: Path, duration: float, interval: float,
                progress: Progress = _no_progress) -> list[tuple]:
    """As fotos do mapa, como uma árvore: o som (de graça) é a raiz. Onde o som é mais forte (40% da live), fotos
    próximas; no resto, poucas fotos, para conferir se tem algo que o som não mostra. Nenhum trecho fica sem foto.
    No total sai uns 15% a menos de fotos que o mapa de foto em foto. PAJAU_ARVORE=0 volta ao mapa de antes.
    Sem som (ou se a medição falhar), o mapa é o de antes."""
    from .analysis.audio import hot_blocks
    from .analysis.frames import keyframe_gap, sample_frames

    def even() -> list[tuple]:
        frames = sample_frames(path, output / f"mapa-{interval:g}", interval, fast=True)
        return frames + _loud_photos(path, output, duration, [t for t, _ in frames], progress=progress)

    if os.getenv("PAJAU_ARVORE", "1").strip() == "0":
        return even()
    try:
        progress(0.03, "Medindo o som da live para saber onde olhar de perto...")
        sound = _sound(path, output, duration)
        hot = hot_blocks(sound[0])
    except Exception as error:
        problem("árvore do mapa", error)
        return even()
    if not hot.any() or hot.all():
        return even()
    calm = min(30.0, 3 * interval)
    hot_seconds = float(hot.sum()) * 10
    budget = 0.85 * duration / interval - (duration - hot_seconds) / calm  # fotos que sobram para a parte quente
    fine = round(min(interval, max(keyframe_gap(path), hot_seconds / max(budget, 1.0), 1.0)), 1)
    progress(0.05, "Tirando fotos da live: de perto onde o som é forte, de longe no resto...")
    kept, last = [], -calm
    for t, photo in sample_frames(path, output / f"mapa-arvore-{fine:g}", fine, fast=True):
        if hot[min(int(t // 10), len(hot) - 1)] or t - last >= calm - 0.05:
            kept.append((t, photo))
            last = t
    return kept + _loud_photos(path, output, duration, [t for t, _ in kept], sound, progress)


def live_output(path: Path) -> Path:
    """A pasta da live em output/: sempre a mesma para o mesmo arquivo."""
    stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in path.stem)[:40] or "live"
    return Path("output") / f"{stem}-{_fingerprint(path)[:10]}"


def _scout(path: Path, output: Path, duration: float, segments: list[dict], who_text: str, progress: Progress) -> list[dict]:
    """As melhores sequências de luta da live (ai/scout.py). A IA revê as lutas uma vez só; sem ela, tudo segue como antes."""
    from .ai import scout
    if not scout.enabled():
        return []
    notes = scout.saved(output)
    folder = output / "olheiro"
    if notes is None:
        try:
            try:
                from .analysis.audio import hot_blocks
                hot = [(i * 10.0, i * 10.0 + 10) for i, loud in enumerate(hot_blocks(_sound(path, output, duration)[0])) if loud]
            except Exception as error:  # sem som, só as lutas que o mapa achou
                problem("som para o olheiro", error)
                hot = []
            spans = scout.fights(segments, hot, duration)
            notes, usage = scout.watch(path, spans, folder, who_text, progress) if spans else ([], "sem lutas")
            scout.save(output, notes, usage)
        except Exception as error:
            problem("ia.olheiro", error, pasta=output.name)
            return []
        finally:
            shutil.rmtree(folder, ignore_errors=True)
    return scout.sequences(notes)


def find_segments_with_map(
    source: str,
    briefing: str,
    avoid: str,
    target_duration: float,
    ignore_intervals: list[list[float]] | None = None,
    progress: Progress = _no_progress,
    reuse_map: bool = True,
    whole: bool = False,
    each: float = 0.0,
    game: str = "",
) -> tuple[Path, list[Candidate], str]:
    """Etapa 1 (mapa da live) + preparação da etapa 2 (zoom e fala nos trechos escolhidos).

    Se a live já foi mapeada (mapa.json), a IA escolhe pelo índice em texto, sem olhar as fotos de novo.
    Se o índice não tiver o que foi pedido, olha a live inteira como da primeira vez.
    each: duração de cada Short (0 no horizontal). Short precisa de espaço em volta do momento para a cena correr.
    whole (sem cortes no meio): não precisa de mapa, o único trecho é o vídeo todo."""
    from .ai import scout, who
    from .ai.plan import build_live_map, build_map_from_index
    from .analysis.audio import extract_mono_audio
    from .analysis.frames import sample_frames
    from .download.youtube import probe_video

    path = Path(source)
    output = live_output(path)
    output.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()

    duration = float(probe_video(path)["duration"])
    (output / "project.json").write_text(json.dumps({
        "source": source, "video_path": str(path.resolve()), "duration": duration,
        "settings": {"export_mode": "precise"}, "cuts": [],
    }, ensure_ascii=False), encoding="utf-8")

    muted_file = output / "mudo.json"
    if not muted_file.exists():
        progress(0.02, "Verificando se a live tem trechos sem áudio...")
        from .analysis.audio import find_muted_ranges
        muted_file.write_text(json.dumps(find_muted_ranges(path)), encoding="utf-8")
    muted = [tuple(item) for item in json.loads(muted_file.read_text(encoding="utf-8"))]

    # Até ~900 fotos pequenas (uns 45 mil tokens): com uma a cada 20 s, quase toda finalização ficava entre duas fotos.
    interval = min(float(os.getenv("PAJAU_MAPA_SEGUNDOS", "20") or 20), max(4.0, math.ceil(duration / 900)))
    index_file = output / "mapa.json"
    live_map, found = None, []
    people = {} if whole else who.identify(path, output, duration, game)
    who_text = who.prompt_text(people)
    briefing = f"{briefing}\n{who_text}".strip()
    look = lambda index, low, high: [] if people.get("tem_luta") is False else _scout(
        path, output, duration, index.get("segmentos", []), who_text,
        lambda fraction, text: progress(low + (high - low) * fraction, text))
    if whole:
        low, high = 0.0, duration
        for start, end in sorted(ignore_intervals or []):  # "pular" só vale nas pontas
            low = end if start <= low < end else low
        for start, end in sorted(ignore_intervals or [], reverse=True):
            high = start if start < high <= end + 1 else high
        live_map, usage_text = {"segmentos": []}, "sem mapa (vídeo sem cortes no meio)"
    elif reuse_map and (index := _good_index(index_file)):
        found = look(index, 0.05, 0.15)
        progress(0.15, "Live já mapeada: a IA escolhe pelo índice, sem olhar as fotos de novo...")
        live_map, usage_text = build_map_from_index(index, briefing, avoid, target_duration, _for_choice(found))
        if any(raw.get("usar") for raw in live_map.get("segmentos", [])):
            usage_text = f"pelo índice, sem fotos: {usage_text}"
        else:
            progress(0.15, "O índice não tinha isso. Olhando a live inteira de novo...")
            live_map = None

    if live_map is None:
        progress(0.05, "Tirando fotos da live inteira para o mapa...")
        frames = sorted(_map_frames(path, output, duration, interval, progress), key=lambda f: f[0])
        for start, end in ignore_intervals or []:
            frames = [f for f in frames if not start <= f[0] <= end]
        progress(0.15, f"IA olhando o mapa da live ({len(frames)} fotos)...")
        live_map, usage_text = build_live_map(frames, output / f"mapa-{interval:g}-folhas", briefing, avoid, target_duration)
        index_file.write_text(json.dumps(live_map, ensure_ascii=False, indent=2), encoding="utf-8")
        found = look(live_map, 0.22, 0.31)
        if any(q["forca"] == 3 for q in found):  # o mapa escolheu de longe; agora escolhe sabendo o que o olheiro viu
            progress(0.31, "A IA está escolhendo os trechos com o que o olheiro viu...")
            try:
                better, more = build_map_from_index(live_map, briefing, avoid, target_duration, _for_choice(found), True)
                if any(raw.get("usar") for raw in better.get("segmentos", [])):
                    live_map, usage_text = better, f"{usage_text} · escolha: {more}"
            except Exception as error:
                problem("ia.escolha com olheiro", error, pasta=output.name)

    chosen = [(low, high, "O vídeo inteiro, já pronto", 0)] if whole and high - low >= 5 else []
    live_map["segmentos"] = scout.strengthen(live_map.get("segmentos", []), found)
    segments = _strongest(live_map["segmentos"], target_duration, each)
    if not each and not whole:
        segments = _with_story(live_map.get("segmentos", []), segments, avoid)
    for raw in segments:
        margin = max(interval, _margin(raw, segments, each))
        start = max(0.0, float(raw["start"]) - margin)
        end = min(duration, float(raw["end"]) + margin)
        if chosen and start < chosen[-1][1]:  # a folga de um trecho não repete o vizinho
            start = chosen[-1][1]
        if any(a <= start and end <= b for a, b in ignore_intervals or []):
            continue  # o pedido mandou pular esse pedaço da live
        if end - start >= 5:
            label = STORY.get(raw.get("cena") or "")
            text = str(raw.get("descricao", ""))
            if raw.get("luta") == "boss" and not label and not scout.BOSS.search(text):
                text = f"Boss: {text}"
            chosen.append((start, end, f"[{label}] {text}" if label else text, int(raw.get("short") or 0)))
    if not chosen:
        return output, [], live_map.get("resumo", "")

    total = sum(end - start for start, end, *_ in chosen)
    # Uma foto a cada 2 s (até ~900 no total): é o que permite ver o golpe, e não só o antes e o depois.
    step = max(2.0, math.ceil(2 * total / 900) / 2)
    candidates = []
    for index, (start, end, description, short) in enumerate(chosen, 1):
        progress(0.35 + 0.3 * index / len(chosen), f"Zoom no trecho {index} de {len(chosen)}: {description[:60]}")
        zoom = sample_frames(path, output / "zoom" / f"{start:.0f}-{end:.0f}-{step:.0f}", step, start, end - start)
        silent = sum(max(0.0, min(end, b) - max(start, a)) for a, b in muted)
        if silent > 0.5 * (end - start):
            description += " [ATENÇÃO: este trecho está sem áudio na live original]"
        for seq in found:
            if seq["forca"] > 1 and min(end, seq["end"]) - max(start, seq["start"]) >= 0.5 * (seq["end"] - seq["start"]):
                description += f" [OLHEIRO, força {seq['forca']}: {scout.describe(seq)}]"
        candidates.append(Candidate(
            id=f"segmento-{index:02d}", start=start, end=end, score=1.0,
            previews=[str(f) for _, f in zoom], frame_times=[t for t, _ in zoom], description=description, short=short,
        ))

    if transcription_enabled():
        progress(0.7, "Transcrevendo a fala dos trechos escolhidos...")
        wav = extract_mono_audio(path, Path("cache") / output.name / "mono.wav") \
            if not (Path("cache") / output.name / "mono.wav").exists() else Path("cache") / output.name / "mono.wav"
        spoken: list[tuple[float, float]] = []
        texts = transcribe_windows(wav, [(c.start, c.end) for c in candidates], max_chars=6000, with_times=True,
                                   spans=spoken)
        for candidate, text in zip(candidates, texts):
            candidate.transcript = text
        (output / "falas.json").write_text(json.dumps(sorted(set(spoken))), encoding="utf-8")  # #47: frases inteiras

    (output / "candidates.json").write_text(
        json.dumps([asdict(c) for c in candidates], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output / "analise.json").write_text(json.dumps({
        "segundos": round(time.monotonic() - started), "mapa_uso": usage_text,
    }, ensure_ascii=False), encoding="utf-8")
    return output, candidates, muted_warning(output) + live_map.get("resumo", "")


def _for_choice(found: list[dict]) -> list[dict]:
    """O que o olheiro viu, em texto curto, só as sequências que valem a pena (as 40 melhores, na ordem da live)."""
    from .ai import scout
    best = sorted((q for q in found if q["forca"] > 1), key=lambda q: -q["pontos"])[:40]
    return [{"start": round(q["start"]), "end": round(q["end"]), "forca": q["forca"], "o_que": scout.describe(q)}
            for q in sorted(best, key=lambda q: q["start"])]


def _good_index(path: Path) -> dict | None:
    """O mapa guardado, se foi feito com fotos suficientes (os antigos, sem "forca", perdiam quase toda a ação)."""
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return index if any("forca" in s for s in index.get("segmentos", [])) else None


def _margin(segment: dict, segments: list[dict], each: float) -> float:
    """Momento curto demais para um Short (o mapa às vezes marca só o auge): abre para os lados até dar umas 2 vezes a duração."""
    group = [s for s in segments if s.get("short", 0) == segment.get("short", 0)]
    total = sum(float(s["end"]) - float(s["start"]) for s in group)
    return min(45.0, max(0.0, 2 * each - total) / (2 * len(group)))


def share(candidates: list[Candidate], count: int, target: float) -> list[list[Candidate]]:
    """Vários Shorts de uma vez: o material de cada um. Vale a divisão que o mapa fez; sem ela, ou se ficou alguém sem nada,
    a gravação é dividida em partes seguidas. Quem ficou com pouco recebe também os trechos mais perto."""
    ordered = sorted(candidates, key=lambda c: c.start)
    size = lambda group: sum(c.end - c.start for c in group)
    groups = [[c for c in ordered if c.short == n] for n in range(1, count + 1)]
    if not all(groups):
        while len(ordered) < count:  # uma luta só para vários Shorts: cada um fica com uma parte dela
            longest = max(ordered, key=lambda c: c.end - c.start)
            if longest.end - longest.start < 2 * max(10.0, 0.5 * target):
                break
            middle, at = (longest.start + longest.end) / 2, ordered.index(longest)
            halves = []
            for name, low, high in (("a", longest.start, middle), ("b", middle, longest.end)):
                photos = [(t, p) for t, p in zip(longest.frame_times, longest.previews) if low <= t < high]
                halves.append(replace(longest, id=f"{longest.id}{name}", start=low, end=high,
                                      **({"frame_times": [t for t, _ in photos], "previews": [p for _, p in photos]}
                                         if photos else {})))
            ordered[at:at + 1] = halves
        count = min(count, len(ordered))
        groups = [ordered[len(ordered) * n // count: len(ordered) * (n + 1) // count] for n in range(count)]
    result = []
    for group in groups:
        group, center = list(group), sum(c.start + c.end for c in group) / (2 * len(group))
        for other in sorted((c for c in ordered if c not in group), key=lambda c: abs((c.start + c.end) / 2 - center)):
            if size(group) >= 1.5 * target:
                break
            group.append(other)
        result.append(sorted(group, key=lambda c: c.start))
    return result


STORY = {"encontro": "CENA DO JOGO: encontro com o boss, antes da luta", "vitoria": "CENA DO JOGO: vitória, fecha a luta",
         "chegada": "CHEGADA a uma área nova"}
NO_STORY = re.compile(r"cutscene|cinem[aá]tic|cenas? do jogo|trailer", re.IGNORECASE)


def _with_story(segments: list[dict], used: list[dict], avoid: str) -> list[dict]:
    """Vídeo longo: se a luta de um boss entra, o encontro (antes dela) e a vitória (depois) também vêm como candidatos,
    mesmo que o mapa, feito para outro pedido, não tenha marcado. Sem eles o vídeo vira uma lista de golpes.
    A IA que monta decide quanto usar (montage.cutscenes limita). Só fica de fora se o pedido proibir cutscene."""
    if NO_STORY.search(avoid or ""):
        return used
    fights = [u for u in used if not u.get("cena")]
    extra = []
    for scene in segments:
        kind = scene.get("cena")
        if kind not in ("encontro", "vitoria") or scene in used:
            continue
        gap = (lambda u: float(u["start"]) - float(scene["end"])) if kind == "encontro" else \
            (lambda u: float(scene["start"]) - float(u["end"]))
        if any(-5 <= gap(u) <= 180 for u in fights):
            extra.append({**scene, "usar": True})
    return sorted(used + extra, key=lambda s: float(s["start"]))


def _strongest(segments: list[dict], target: float, each: float = 0.0) -> list[dict]:
    """Os trechos que o mapa mandou usar, em ordem. Se são muitos, só os mais fortes: assim cabem mais fotos de cada um."""
    used = [s for s in segments if s.get("usar")]
    limit, total, kept = max(600.0, 4 * target), 0.0, []
    for segment in sorted(used, key=lambda s: -int(s.get("forca") or 2)):
        total += float(segment["end"]) - float(segment["start"])
        own = sum(float(s["end"]) - float(s["start"]) for s in kept if s.get("short", 0) == segment.get("short", 0))
        if not kept or total <= limit or int(segment.get("forca") or 2) == 3 or own < 2 * each:
            kept.append(segment)
    return sorted(kept, key=lambda s: float(s["start"]))


def muted_warning(output: Path) -> str:
    """Aviso legível dos trechos mudos da live, ou texto vazio."""
    try:
        muted = json.loads((output / "mudo.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not muted:
        return ""
    clock = lambda s: f"{int(s // 3600)}:{int(s % 3600 // 60):02d}:{int(s % 60):02d}"
    ranges = ", ".join(f"{clock(a)}–{clock(b)}" for a, b in muted)
    return f"⚠️ A live original não tem áudio em: {ranges}. Os cortes nesses trechos sairão mudos. "


def _teach(output: Path, clean: list[dict], sheet: dict, briefing: str, plan: ReviewPlan, warnings: list[str]) -> list[dict]:
    """Modo tutorial (ai/tutorial.py): a IA escreve os passos nas cenas já escolhidas e os títulos de dica."""
    from .ai import tutorial
    try:
        clean, titles, usage = tutorial.teach(video_path(output), clean, sheet.get("mecanica", ""), briefing,
                                              output / "tutorial", (plan.publication or {}).get("idioma", "pt"))
    except Exception as error:
        problem("ia.tutorial", error, pasta=output.name)
        warnings.append(f"⚠️ Não consegui escrever os passos do tutorial ({error}): o vídeo sai sem os textos.")
        return clean
    if titles:
        plan.publication = {**(plan.publication or {}), "titles": titles}
    plan.usage = f"{plan.usage} · tutorial: {usage}" if plan.usage else usage
    if not any(item.get("steps") for item in clean):
        warnings.append("⚠️ A IA não achou nas cenas um momento claro para ensinar: confira os trechos.")
    return clean


def _direct(output: Path, clean: list[dict], spare: list[dict], avoid: str, briefing: str, plan: ReviewPlan,
            warnings: list[str], target: float, hits: list[dict]) -> tuple[list[dict], list[dict]]:
    """O diretor (ai/director.py) vê a montagem inteira; as cenas fracas e as partes mortas saem (montage.polish)."""
    from . import montage
    from .ai import director
    from .analysis import rules as guard
    folder = output / "diretor"
    try:
        verdicts, usage, menus = director.watch(video_path(output), clean + spare, briefing, avoid, folder)
    except Exception as error:
        problem("ia.diretor", error, pasta=output.name)
        warnings.append(f"⚠️ Não consegui assistir à montagem antes de mostrar ({error}): confira cada cena.")
        return clean, spare
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    warnings.append(f"Diretor: {usage}")
    dark = guard.blacks(output)  # o escuro de um golpe especial nunca é parte morta, diga o diretor o que disser
    for verdict in verdicts.values():
        verdict["mortas"] = guard.spare_blacks(verdict.get("mortas", []), dark)
    pool = [{**item, "cinematic": verdicts.get(n, {}).get("cinematica", item.get("cinematic", ""))}
            for n, item in enumerate(clean + spare)]  # ele viu a cena segundo a segundo: sabe melhor se é cutscene
    clean, spare = pool[:len(clean)], pool[len(clean):]
    hits += [{"em": v["impacto"], "forca": v["nota"], "folga": 1.0} for v in verdicts.values() if v.get("impacto")]
    clean, spare, removed, notes = montage.polish(clean, spare, verdicts, target, guard.enforce)
    if menus:  # o menu que passa em 1 ou 2 s: o diretor apontou um de cada tipo, o PC acha todos quadro a quadro
        from .analysis import overlay
        found = []
        for menu in menus:
            try:
                found += [(a, b, "menu na tela") for a, b in
                          overlay.find(video_path(output), menu, [(i["start"], i["end"]) for i in clean + spare])]
            except Exception as error:
                problem("menu quadro a quadro", error, pasta=output.name)
        clean, gone = guard.enforce(clean, found)
        spare = guard.enforce(spare, found)[0]
        removed += gone
    plan.removed += removed
    plan.montage += notes
    return clean, spare


def _inspect(output: Path, clean: list[dict], spare: list[dict], avoid: str, briefing: str, plan: ReviewPlan,
             warnings: list[str], ranges: list[tuple[float, float, str]], limits: dict[str, float], aspect: str,
             target: float, rules: bool, keep_order: bool, asked_start: bool, allowed: set[str],
             hits: list[dict]) -> tuple[list[dict], list[dict]]:
    """O fiscal (ai/check.py): corta o que é proibido e arruma a abertura e o final (montage.py).

    Short (ou vídeo curto com regras), olha tudo a 4 fotos por segundo. Senão, só a abertura, o final e outros começos."""
    from . import montage
    from .ai import check
    from .analysis import rules as guard
    from .export.shorts import reaction_peaks
    seconds = lambda items: sum(item["end"] - item["start"] for item in items)
    full = (rules or aspect == "9:16") and seconds(clean) <= check.MAX_SECONDS
    room = check.MAX_SECONDS if rules else 1.5 * target  # sem regra para conferir nas reservas, gasta menos
    if rules and not full:
        warnings.append("Vídeo longo: o que você mandou ignorar foi conferido com uma foto por segundo, não quadro a quadro.")
    checked = []  # reservas que cabem na conferência; as outras ficam de fora, para não oferecer trecho sem conferir
    for item in spare:
        if not full or seconds(clean) + seconds(checked) + item["end"] - item["start"] <= room:
            checked.append(item)
    video, folder = video_path(output), output / "fiscal"
    peaks = lambda start, end: reaction_peaks(video, start, end)
    try:
        seen, usage = check.inspect(video, montage.windows(clean, checked, limits, full, peaks), avoid, briefing, folder,
                                    peaks)
    except Exception as error:
        problem("ia.fiscal", error, pasta=output.name)
        if rules:
            warnings.append(f"⚠️ A conferência quadro a quadro falhou ({error}): confira os trechos.")
        return clean, spare
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    warnings.append(f"Fiscal: {usage}")
    hits += [{**hit, "folga": 0.5} for hit in seen.get("impactos") or []]
    found = [(f["de"] - 0.4, f["ate"] + 0.3, f["o_que"] if f["tipo"] == "outro" else f["tipo"]) for f in seen["achados"]
             if f["tipo"] not in allowed]
    banned = ranges + found + [(r["de"], r["ate"], r["tipo"]) for r in plan.removed]  # o que o diretor já tirou (menu)
    # O final primeiro: a abertura conta as posições da lista que o fiscal viu, então guarda o trecho antes de mudar.
    opening, ending = seen["abertura"], seen["final"]
    chosen = (clean + checked)[opening["trecho"]] if opening else None
    if ending:
        clean, checked, note = montage.close_strong(clean, checked, ending, banned, limits, aspect, target, keep_order)
        plan.montage += [note] * bool(note)
    if opening:
        place = next((i for i, item in enumerate(clean + checked)
                      if (item["id"], item["start"]) == (chosen["id"], chosen["start"])), -1)
        clean, checked, note = montage.open_strong(clean, checked, {**opening, "trecho": place}, banned, aspect, target,
                                                   keep_order or (asked_start and aspect != "9:16"))
        plan.montage += [note] * bool(note)
    if aspect == "9:16" and not asked_start:  # #49: Short de luta abre com a prévia do golpe mais forte
        clean, note = montage.preview(clean, (seen.get("impactos") or []) + [h for h in hits if h.get("boss")], banned)
        plan.montage += [note] * bool(note)
    clean, removed = guard.enforce(clean, found)
    plan.removed += removed
    return clean, guard.enforce(checked, found)[0]


def _boss_falls(output: Path, items: list[dict], warnings: list[str]) -> list[float]:
    """Os segundos dos golpes finais de boss em volta dos trechos (analysis/boss.py)."""
    from .analysis import boss
    from .analysis.rules import _deaths, live_folder
    live = live_folder(output)
    try:
        known = json.loads((live / "eventos.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}
    notes: list[str] = []
    found = boss.falls(video_path(output), live, items, _deaths(known), notes)
    warnings += notes
    return found


def _mark_dominance(output: Path, candidates: list[Candidate], ranges: list[tuple], warnings: list[str]) -> None:
    """Modo Estilo: nas lutas de boss, o PC mede onde o jogador mais tirou vida sem apanhar e conta para quem monta."""
    from .ai.scout import BOSS
    from .analysis import boss
    from .analysis.rules import live_folder
    fights = [c for c in candidates if BOSS.search(c.description) and not c.description.startswith("[CENA DO JOGO")]
    try:
        found = boss.dominate(video_path(output), live_folder(output), [(c.start, c.end) for c in fights],
                              [(a, b) for a, b, _ in ranges], warnings)
    except Exception as error:
        problem("domínio no boss", error, pasta=output.name)
        return
    for c in fights:
        for w in found:
            if c.start <= w["start"] and w["end"] <= c.end:
                c.description += (f" [DOMÍNIO medido: t={w['start']:.0f} a {w['end']:.0f}, tirou {100 * w['tirou']:.0f}% da vida "
                                  "do boss sem apanhar]")


def plan_with_ai(output: Path, candidates: list[Candidate], briefing: str, avoid: str, target_duration: float,
                 aspect: str = "16:9", progress: Progress = _no_progress, sheet: dict | None = None,
                 channel: str = "", used: list[tuple[float, float]] = (), quality: bool = True,
                 choice: str = "pt") -> ReviewPlan:
    """Plano da IA com as regras do pedido valendo à força (ver analysis/rules.py): o que é proibido é medido
    antes, vai para a IA evitar, e o que ainda sobrar é cortado do plano. `sheet` é a ficha do pedido (ai/intent.py);
    sem ela (linha de comando), as regras saem das palavras do texto. `channel` é o canal em texto (channel_prompt).
    `used`: o que já está em outro Short do mesmo pedido. `quality`: "1440p 60FPS" no título do vídeo longo.
    `choice`: o idioma da publicação (language.py)."""
    from . import montage
    from .ai import intent, who
    from .ai.config import env_flag
    from .analysis import rules as guard
    started = time.monotonic()
    rules = guard.wanted(avoid, briefing) if sheet is None else set(sheet["proibir"])
    keep_black = guard.asks_for_black(briefing) if sheet is None else sheet["manter_tela_preta"]
    whole = bool(sheet and sheet["inteiro"])
    strict = set(rules)  # o que a pessoa proibiu. Surra sai sempre, menos se ela quer mostrar derrotas.
    if not whole and not (sheet and sheet["mostrar_derrotas"]):
        rules = rules | {"surra", "tela de morte"}
    avoid, asked = intent.full_avoid(avoid, sheet or {}), f"{briefing}\n{intent.for_planner(sheet or {})}".strip()
    asked = f"{asked}\n{who.prompt_text(who.load(guard.live_folder(output)))}".strip()
    ranges, warnings = [], []
    if whole and (strict or avoid.strip()):
        warnings.append("⚠️ Você pediu sem cortes no meio: o que era para ignorar só saiu se estava no começo ou no fim.")
    try:
        ranges, warnings = ([], warnings) if whole else guard.measure(
            output, video_path(output), [(c.start, c.end) for c in candidates], rules,
            lambda done, total: progress(0.5 * done / max(1, total),
                                         f"Medindo golpes e telas pretas: trecho {done + 1} de {total}"),
            keep_black=keep_black,
            speech=[float(t) for c in candidates for t in re.findall(r"\[t=([\d.]+)\]", c.transcript or "")])
    except Exception as error:
        problem("medir trechos", error, pasta=output.name)
        warnings = [f"⚠️ Não consegui medir os trechos ({error}): confira golpes, mortes e telas pretas."]
    ranges = sorted(ranges + [(a, b, "já está em outro Short") for a, b in used])
    for candidate in candidates:
        candidate.forbidden = [{"de": round(a, 1), "ate": round(b, 1), "motivo": kind} for a, b, kind in ranges
                               if b > candidate.start and a < candidate.end]
    if sheet and sheet.get("modo_estilo") and env_flag("PAJAU_BARRA_BOSS", True):
        _mark_dominance(output, candidates, ranges, warnings)
    from .honesty import clean_publication, prove
    # Antes da escolha não se sabe quais trechos entram: só é feito comprovado o que vale para todos os candidatos.
    proven, _ = prove(guard.feats(output, [(c.start, c.end) for c in candidates]), briefing)
    progress(0.5, "A IA está montando o vídeo…")
    plan = build_review_plan(candidates, f"{asked}\nfeitos_comprovados: {', '.join(sorted(proven)) or 'nenhum'}",
                             target_duration, avoid=avoid, aspect=aspect, channel=channel, choice=choice)
    if choice != "pt":  # vai junto dos textos: capa, capítulos e envio seguem o mesmo idioma
        plan.publication = {**(plan.publication or {}), "idioma": choice}
    if whole and plan.items:
        only = max(plan.items, key=lambda item: item.end - item.start)
        start, end = min(i.start for i in plan.items), max(i.end for i in plan.items)
        plan.items, plan.reserves = [replace(only, start=start, end=min(end, start + target_duration), transition="corte")], []
    clean, plan.removed = guard.enforce([asdict(item) for item in plan.items], ranges)
    spare, _ = guard.enforce([asdict(item) for item in plan.reserves], ranges)
    scenes, hits = sheet["cinematicas"] if sheet else [], []
    limits = {c.id: (c.start, c.end) for c in candidates}
    banned = lambda: sorted(ranges + [(r["de"], r["ate"], r["tipo"]) for r in plan.removed])

    def tidy(items: list[dict], extra: list[dict], grow: bool, lead: bool = False) -> tuple[list[dict], list[dict]]:
        items, gone = montage.cutscenes(items, scenes, target_duration, aspect)
        plan.removed += gone
        extra = [i for i in extra if not i.get("cinematic") or "todas" in scenes]
        return montage.flow(items, extra, banned(), limits, target_duration, aspect, grow, lead)

    if not whole:
        clean, spare = tidy(clean, spare, True, aspect == "9:16")
    long_video = aspect != "9:16" or sum(i["end"] - i["start"] for i in clean) > 150
    if clean and not whole and long_video and env_flag("PAJAU_DIRETOR", True):
        progress(0.7, "O diretor está assistindo à montagem, cena por cena…")
        clean, spare = _direct(output, clean, spare, avoid, asked, plan, warnings, target_duration, hits)
        clean, spare = tidy(clean, spare, False)
    falls: list[float] = []
    if clean and not whole and env_flag("PAJAU_BARRA_BOSS", True):  # #48: o golpe final do boss, pela barra dele
        progress(0.78, "Medindo a barra de vida do boss…")
        falls = _boss_falls(output, clean, warnings)
        hits += [{"em": fall - 0.2, "forca": 3, "folga": 0.5, "boss": True} for fall in falls]
        clean, notes = montage.after_fall(clean, falls, banned())
        plan.montage += notes
    if clean and not whole and env_flag("PAJAU_FISCAL", True):
        progress(0.8, "O fiscal está conferindo os trechos, a abertura e o final…")
        clean, spare = _inspect(output, clean, spare, avoid, asked, plan, warnings, ranges,
                                {c.id: c.end for c in candidates}, aspect, target_duration,
                                bool(strict or avoid.strip()), bool(sheet and sheet["ordem_da_live"]),
                                bool(sheet and sheet["comeco"]),
                                # Golpe e morte só saem se o pedido proíbe. Sem a ficha, na dúvida, o campo Ignorar decide.
                                ({"golpe sofrido", "morte"} - rules if sheet or not avoid.strip() else set())
                                | ({"surra"} - rules), hits)
        # O que a conferência tirou volta em cenas limpas. No horizontal só por reservas, que o diretor já viu.
        clean, spare = tidy(clean, spare, aspect == "9:16")
    if clean and not whole:  # #47: começo e fim nunca no meio de uma frase
        try:
            spoken = [tuple(p) for p in json.loads((guard.live_folder(output) / "falas.json").read_text(encoding="utf-8"))]
        except (OSError, ValueError):
            spoken = []
        clean = montage.whole_speech(clean, spoken, banned())
    if falls:  # o fiscal pode ter encurtado o final: o golpe final continua dentro
        clean, _ = montage.after_fall(clean, falls, banned())
    if plan.items and not clean:
        plan.summary = ("Nenhuma cena escolhida passou na conferência (parada, sem sentido ou com algo que você mandou "
                        "ignorar), e vídeo ruim não vale a pena gerar. Tente outro pedido ou outra live. ") + plan.summary
    if clean and not whole:  # o escuro do golpe especial nunca fica pela metade na borda de um trecho
        clean = guard.whole_blacks(clean, guard.blacks(output), ranges, plan.removed)
    from .export.transitions import lively, only_allowed
    if sheet and sheet["transicoes"]:
        clean = only_allowed(clean, sheet["transicoes"])
    elif not whole:
        clean = lively(clean)
    if clean and not whole and hits:
        from .export.effects import snap
        source = video_path(output)
        hits = [{**hit, "em": snap(source, hit["em"], hit["folga"])} for hit in hits]
        clean = montage.effects(clean, hits, aspect, sheet["camera_lenta"] if sheet else "",
                                not (sheet and sheet["zoom_reacoes"] == "nao"))
    if clean and sheet and sheet.get("tutorial"):
        clean = _teach(output, clean, sheet, briefing, plan, warnings)
    total = sum(item["end"] - item["start"] for item in clean)
    if clean and sheet and not whole and total < 0.85 * target_duration:
        warnings.append(f"⚠️ Ficou com {intent.length_text(total)} dos {intent.length_text(target_duration)} pedidos: não havia "
                        "mais trechos bons que obedecessem ao pedido.")
    plan.removed = [r for r in plan.removed if r["tipo"] != "já está em outro Short"]
    if clean and plan.removed:  # o texto da IA foi escrito antes de a conferência tirar cenas
        plan.summary = f"Depois da conferência ficou com {intent.length_text(total)}. Sobre a escolha: {plan.summary}"
    plan.items, plan.reserves = [PlanItem(**item) for item in clean], [PlanItem(**item) for item in spare]
    plan.warnings = warnings
    used = [(c.start, c.end) for c in candidates if any(i.id == c.id for i in plan.items)]
    proven, denied = prove(guard.feats(output, used), briefing)
    plan.warnings += denied
    plan.publication = clean_publication(
        plan.publication, next((i.chapter for i in plan.items if i.chapter), language.fallback_title(choice)), proven)
    if sheet and sheet["gancho"] == "nao":
        plan.publication["hook"] = ""
    elif sheet and sheet["gancho_texto"]:
        plan.publication["hook"] = sheet["gancho_texto"]
    from .export.quality import source_label
    label = source_label(video_path(output))
    plan.publication = no_false_quality(plan.publication, label)
    if quality and aspect != "9:16":
        plan.publication = quality_tag(plan.publication, label)
    _translate(output, plan)
    write_publication(output, plan.publication, [asdict(item) for item in plan.items], aspect)
    log_run(output, candidates, plan, briefing, avoid, target_duration, time.monotonic() - started)
    (output / "ia-plan.json").write_text(json.dumps({
        "provider": plan.provider,
        "briefing": briefing,
        "ignorar": avoid,
        "roteiro": plan.script,
        "summary": plan.summary,
        "usage": plan.usage,
        "approved": [asdict(item) for item in plan.items],
        "reservas": [asdict(item) for item in plan.reserves],
        "rejected": plan.rejected,
        "publication": plan.publication,
        "removidos": plan.removed,
        "avisos": plan.warnings,
        "montagem": plan.montage,
        "ficha": sheet,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return plan


def _translate(output: Path, plan: ReviewPlan) -> None:
    """Canal com dois idiomas: guarda a tradução junto dos textos. Se falhar, o vídeo sai só no idioma principal."""
    target = language.second(plan.publication.get("idioma", "pt"))
    if not target or not plan.items or not plan.publication.get("titles"):
        return
    from .ai.translate import translate
    try:
        plan.publication["traducao"], usage = translate(
            plan.publication, [i.chapter for i in plan.items + plan.reserves], target)
        plan.usage = f"{plan.usage} · tradução: {usage}" if plan.usage else usage
    except Exception as error:
        problem("ia.traducao", error, pasta=output.name)
        plan.warnings.append(f"⚠️ Não consegui traduzir os textos para o {language.NAMES[target]} ({error}): "
                             "eles saem só no idioma principal.")


def video_path(output: Path) -> str:
    return json.loads((output / "project.json").read_text(encoding="utf-8"))["video_path"]


def export_plan(output: Path, items: list[PlanItem] | list[dict], aspect: str, shorts: dict | None = None,
                notes: list[str] | None = None, progress=None, hook: str = "", fade_out: float = 0.0,
                titles: bool = True) -> Path:
    """`titles`: o nome do capítulo na tela do vídeo longo (o Modo Estilo sai sem texto nenhum)."""
    from .export.ffmpeg import export_cuts
    from .export.transitions import join_with_transitions, recompresses

    project = json.loads((output / "project.json").read_text(encoding="utf-8"))
    rows = [item if isinstance(item, dict) else asdict(item) for item in items]
    if not rows:
        raise RuntimeError("Nenhum trecho aprovado para exportar.")
    if aspect != "9:16" and titles:
        from .export.cards import chapter_cards
        rows = chapter_cards(rows)
    cuts = [Cut(start=float(row["start"]), end=float(row["end"]), score=float(row.get("confidence", 1.0))) for row in rows]
    sources = [row.get("source") or project["video_path"] for row in rows]

    stamp = datetime.now().strftime("%H%M%S")
    if aspect == "9:16":  # o que o corte não diz (corte feito por fora, ou só a altura da câmera) vem do que a pessoa salvou
        from .export.shorts import load_settings
        shorts = {**load_settings(), **(shorts or {})}
    focuses = [float(row.get("focus", 0.5)) for row in rows]
    clips_dir = output / f"clips-{stamp}"
    transitions = [row.get("transition", "corte") for row in rows]
    clips: list[Path] = []
    runs = [(0, len(rows))] if len(set(sources)) == 1 else \
        [(a, next((b for b in range(a + 1, len(rows)) if sources[b] != sources[a]), len(rows)))
         for a in range(len(rows)) if a == 0 or sources[a] != sources[a - 1]]
    fps = ""
    if len(runs) > 1:  # gravações diferentes precisam do mesmo fps para as transições emendarem
        from .export.effects import source_info
        rate = lambda text: float(text.partition("/")[0]) / float(text.partition("/")[2] or 1)  # "60000/1001" → 59.94
        rates = [rate(source_info(s)[0]) for s in dict.fromkeys(sources)]
        fps = "60" if max(rates) > 45 else "30"
    for number, (a, b) in enumerate(runs):  # várias lives (#57): cada sequência de trechos corta da sua gravação
        clips += export_cuts(sources[a], cuts[a:b], clips_dir / f"{number:02d}" if len(runs) > 1 else clips_dir, aspect,
                             "precise", focuses=focuses[a:b], shorts=shorts, notes=notes, progress=progress,
                             hook=hook if a == 0 else "", fade_out=fade_out if b == len(rows) else 0.0, looks=rows[a:b],
                             draft=recompresses(transitions), fps=fps)
    final = join_with_transitions(clips, transitions, output / f"video-final-{stamp}.mp4")
    # Os cortes soltos só servem para montar o vídeo final: apagar economiza o mesmo tanto de disco que o vídeo.
    shutil.rmtree(clips_dir, ignore_errors=True)
    return final


HISTORY = Path("data") / "historico.md"


def _minutes(seconds: float) -> str:
    return f"{int(seconds // 60)}min{int(seconds % 60):02d}s"


def _read_map_usage(output: Path) -> str:
    try:
        return json.loads((output / "analise.json").read_text(encoding="utf-8")).get("mapa_uso", "")
    except (OSError, ValueError):
        return ""


def log_run(output: Path, candidates: list[Candidate], plan: ReviewPlan, briefing: str, avoid: str,
            target_duration: float, ai_seconds: float) -> None:
    """Acrescenta a execução em data/historico.md, para comparar resultados e custos com o tempo."""
    try:
        project = json.loads((output / "project.json").read_text(encoding="utf-8"))
        analysis = json.loads((output / "analise.json").read_text(encoding="utf-8")).get("segundos")
    except (OSError, ValueError):
        project, analysis = {}, None
    total = sum(item.end - item.start for item in plan.items)
    lines = [
        f"## {datetime.now():%Y-%m-%d %H:%M} — {Path(project.get('video_path', output.name)).name}",
        "",
        f"- **Live:** {_minutes(project.get('duration', 0))} · **pasta:** `{output}`",
        f"- **Pedido:** {briefing or '(vazio)'}",
        f"- **Ignorar:** {avoid or '(vazio)'}",
        f"- **Alvo:** {_minutes(target_duration)} · **gerado:** {len(plan.items)} trechos, {_minutes(total)}",
        f"- **Tempo:** análise local {_minutes(analysis) if analysis else 'reaproveitada'} · IA {_minutes(ai_seconds)}",
        f"- **IA:** {plan.provider} · plano: {plan.usage}",
        *( [f"- **Mapa da live:** {map_usage}"] if (map_usage := _read_map_usage(output)) else [] ),
        f"- **Candidatos:** {len(candidates)}, de {_minutes(min((c.start for c in candidates), default=0))} "
        f"a {_minutes(max((c.end for c in candidates), default=0))} da live",
        *( [f"- **Áudio:** {warning}"] if (warning := muted_warning(output)) else [] ),
        f"- **Resumo da IA:** {plan.summary}",
        "- **Opinião:** _(preencher)_",
        "",
    ]
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    with HISTORY.open("a", encoding="utf-8") as handle:
        if handle.tell() == 0:
            handle.write("# Histórico de cortes\n\nUma entrada por análise. Preencha a opinião depois de ver o vídeo.\n\n")
        handle.write("\n" + "\n".join(lines) + "\n")


def chapters(items: list[dict]) -> list[tuple[float, str]]:
    """Início de cada trecho no vídeo final, já descontando a sobreposição das transições."""
    from .export.effects import extra
    from .export.transitions import TRANSITIONS

    result, position = [], 0.0
    for index, item in enumerate(items):
        if index > 0:
            choice = TRANSITIONS.get(item.get("transition", "corte"))
            position -= choice[1] if choice else 0.0
        name = item.get("chapter") or item.get("kind", "")
        if not result or result[-1][1] != name:  # pedaços do mesmo momento são um capítulo só
            result.append((max(0.0, position), name))
        position += float(item["end"]) - float(item["start"]) + extra({"impact": 0, "effect": "", **item})
    return result


def quality_tag(publication: dict, label: str) -> dict:
    """Põe "1440p 60FPS" no fim dos títulos (se couber nos 100 caracteres do YouTube), na descrição e nas hashtags
    (que viram as tags do vídeo). Só no vídeo longo: no Short ninguém escolhe pela resolução."""
    if not label or not publication:
        return publication
    pub = dict(publication)
    pub["titles"] = [t if label.lower() in t.lower() or len(t) + len(label) + 1 > 100 else f"{t} {label}"
                     for t in pub.get("titles", [])]
    if label.lower() not in pub.get("description", "").lower():
        pub["description"] = (f"{pub.get('description', '').rstrip()}\n\n🎮 Gameplay "
                              f"{'in' if language.main(pub.get('idioma', 'pt')) == 'en' else 'em'} {label}.").lstrip()
    pub["hashtags"] = list(pub.get("hashtags", [])) + [t for t in ("#1440p", "#60fps") if t not in pub.get("hashtags", [])]
    return pub


def no_false_quality(publication: dict, label: str) -> dict:
    """A IA copia "1440p 60FPS" dos títulos antigos do canal. Se a gravação não é assim (`label` vazio), sai."""
    if label or not publication:
        return publication
    clean = lambda text: re.sub(r"[\s|·–—-]*\b1440p\b(\s*60\s*fps\b)?", "", text, flags=re.I).strip()
    return {**publication, "titles": [clean(t) for t in publication.get("titles", [])],
            "hashtags": [t for t in publication.get("hashtags", []) if t.lower() != "#1440p"]}


def publication_text(publication: dict, items: list[dict], aspect: str) -> str:
    """Texto pronto para copiar: títulos, descrição, capítulos (vídeo horizontal) e hashtags."""
    if not publication:
        return ""
    lines = ["## Títulos", ""] + [f"{i}. {title}" for i, title in enumerate(publication.get("titles", []), 1)]
    lines += ["", "## Descrição", "", publication.get("description", "").strip()]
    marks = chapters(items)
    if language.main(publication.get("idioma", "pt")) == "en":  # trecho sem nome usa a etiqueta interna, que é em português
        marks = chapters([{**i, "chapter": i.get("chapter") or "Gameplay"} for i in items])
    # O YouTube só mostra capítulos com 3 ou mais, começando em 0:00 e com pelo menos 10 s cada.
    long_enough = all(b[0] - a[0] >= 10 for a, b in zip(marks, marks[1:]))
    if aspect != "9:16" and len(marks) >= 3 and long_enough:
        lines += [""] + [f"{int(t // 60)}:{int(t % 60):02d} {name}" for t, name in marks]
    hashtags = " ".join(publication.get("hashtags", []))
    if hashtags:
        lines += ["", hashtags]
    covers = [c for c in publication.get("covers", []) if isinstance(c, dict) and c.get("text")]
    if covers:
        lines += ["", "## Ideias de capa", ""] + [f"{i}. {c['text']} — {c.get('why', '')}" for i, c in enumerate(covers, 1)]
    return "\n".join(lines)


def write_publication(output: Path, publication: dict, items: list[dict], aspect: str) -> str:
    text = publication_text(publication, items, aspect)
    if text:
        (output / "publicacao.md").write_text(text + "\n", encoding="utf-8")
    return text


def make_publication_covers(output: Path, publication: dict, items: list[dict], aspect: str,
                            notes: list[str] | None = None, about: str = "", game: str = "",
                            textless: bool = False) -> list[dict]:
    """3 capas. A IA escolhe as cenas olhando as 12 mais fortes (uma imagem só, ~2 mil tokens);
    desligue com PAJAU_CAPA_IA=false. Sem IA, usa as ideias de capa que vieram no plano."""
    from .ai.config import env_flag
    from .export.covers import make_covers, recent_colors, scene_candidates
    notes = notes if notes is not None else []
    video, folder = video_path(output), output / "capas"
    if any(i.get("source") for i in items):  # várias lives (#57): as capas saem da última luta, a do boss final
        video = items[-1].get("source") or video
        items = [i for i in items if (i.get("source") or video) == video]
    ideas = (publication or {}).get("covers") or []
    if env_flag("PAJAU_CAPA_IA", True):
        try:
            scenes = scene_candidates(video, items, folder / "cenas")
            if scenes:
                from .ai.covers_ai import pick_covers
                titles = (publication or {}).get("titles") or []
                context = (titles[0] if titles else "gameplay") + (f"\nCanal: {about[:300]}" if about else "")
                if textless:
                    context += ("\nA capa sai SEM TEXTO: a imagem precisa se segurar sozinha. Prefira o personagem inteiro, em "
                                "pose forte ou no meio de um golpe, grande no quadro e com o fundo simples.")
                picked, usage = pick_covers(scenes, folder / "cenas", context, aspect,
                                            (publication or {}).get("feitos"), (publication or {}).get("idioma", "pt"),
                                            game, recent_colors(folder, game, aspect))
                if picked:
                    ideas = picked
                    notes.append(f"Capas escolhidas pela IA · {usage}")
        except Exception as error:
            problem("ia.capas", error, pasta=folder.name)
            notes.append(f"Capas feitas sem a IA ({error})")
    if textless:
        ideas = [{**idea, "text": ""} for idea in ideas] or [
            {"time": (i["start"] + i["end"]) / 2, "text": ""} for i in items[:3]]
    try:
        return make_covers(video, ideas, items, folder, aspect, game)
    except Exception as error:
        problem("capas", error, pasta=folder.name)
        notes.append(f"Não deu para montar as capas: {error}")
        return []
