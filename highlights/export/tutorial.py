"""Modo tutorial, no PC: o texto que explica cada passo e a imagem congelada.

Cada trecho pode ter "steps": [{"em": segundo da gravação, "texto": "...", "efeito": "" | "congelar"}] (quem escreve é a
IA, em ai/tutorial.py). O texto aparece no passo; "congelar" para a imagem por FREEZE segundos, com o texto em cima e o
som em silêncio. Os tempos acompanham a câmera lenta do trecho (effects.moved).
"""
from __future__ import annotations

from pathlib import Path

FREEZE = 1.8   # segundos de imagem parada
SHOW = 2.6     # quanto o texto fica na tela num passo sem congelar
MOST = 4       # passos por trecho: mais que isso vira aula chata


def steps(item: dict) -> list[dict]:
    """Os passos válidos do trecho, em segundos a partir do começo dele (antes da câmera lenta)."""
    start, end, found = float(item["start"]), float(item["end"]), []
    for step in item.get("steps") or []:
        try:
            at = float(step["em"]) - start
        except (KeyError, TypeError, ValueError):
            continue
        text = " ".join(str(step.get("texto", "")).split())[:60]
        if text and 0.2 <= at <= end - start - 0.2:
            found.append({"t": round(at, 2), "texto": text, "efeito": "congelar" if step.get("efeito") == "congelar" else ""})
    found = sorted(found, key=lambda s: s["t"])[:MOST]
    return [s for i, s in enumerate(found) if i == 0 or s["t"] - found[i - 1]["t"] >= 0.8]  # dois juntos se atropelam


def freezes(item: dict) -> list[float]:
    return [s["t"] for s in steps(item) if s["efeito"] == "congelar"]


def extra(item: dict) -> float:
    """Quanto as imagens congeladas deixam o trecho mais longo."""
    return FREEZE * len(freezes(item))


def timed(item: dict, slow: list[tuple[float, float, float]]) -> list[tuple[float, float, str, bool]]:
    """(começo, fim, texto, congelado) de cada passo, no tempo do trecho pronto (câmera lenta e congelamentos)."""
    from .effects import moved
    result, frozen = [], 0.0
    for step in steps(item):
        at = moved(step["t"], slow) + frozen
        if step["efeito"] == "congelar":
            result.append((at, at + FREEZE + 0.5, step["texto"], True))
            frozen += FREEZE
        else:
            result.append((at, at + SHOW, step["texto"], False))
    return [(a, min(b, nxt[0] - 0.05) if (nxt := next((r for r in result if r[0] > a), None)) else b, text, still)
            for a, b, text, still in result]


def freeze_video(points: list[float], rate: str) -> str:
    """Filtro que repete o quadro de cada ponto (segundos do trecho já com câmera lenta) por FREEZE segundos."""
    top, _, bottom = rate.partition("/")
    fps = float(top) / float(bottom or 1)
    chain, added = [f"fps={rate}"], 0
    for point in sorted(points):
        frames = round(FREEZE * fps)
        chain.append(f"loop=loop={frames}:size=1:start={round(point * fps) + added}")
        added += frames
    chain.append(f"setpts=N/({fps:g}*TB)")
    return ",".join(chain)


def freeze_audio(points: list[float], source: str, target: str) -> str:
    """De `source` a `target`: silêncio de FREEZE segundos em cada ponto, para o som não sair da imagem."""
    points = sorted(points)
    names = "".join(f"[f{i}]" for i in range(len(points) + 1))
    parts = [f"{source}asplit={len(points) + 1}{names}"]
    edges = [0.0, *points]
    pieces = []
    for i, begin in enumerate(edges):
        end = f":{points[i]:.3f}" if i < len(points) else ""
        parts.append(f"[f{i}]atrim={begin:.3f}{end},asetpts=PTS-STARTPTS[g{i}]")
        pieces.append(f"[g{i}]")
        if i < len(points):
            parts.append(f"aevalsrc=0|0:d={FREEZE}:s=48000:c=stereo[z{i}]")
            pieces.append(f"[z{i}]")
    parts.append("".join(pieces) + f"concat=n={len(pieces)}:v=0:a=1{target}")
    return ";".join(parts)


def tips_ass(tips: list[tuple[float, float, str, bool]], path: Path, vertical: bool) -> Path:
    """Os textos do tutorial: grandes, com contorno grosso, em cima (no Short, abaixo do gancho e dos ícones do app)."""
    width, height = (1080, 1920) if vertical else (1920, 1080)
    size, top, side = (132, 600, 60) if vertical else (118, 60, 120)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Dica,Anton,{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&HB4000000,0,0,0,0,100,100,1,0,1,11,6,8,{side},{side},{top},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    from .shorts import YELLOW_ASS, _ass_time
    lines = []
    for start, end, text, still in tips:
        words = text.upper().split()
        if still and words:  # na imagem parada, a última palavra em amarelo: é o "agora!"
            words[-1] = f"{{\\c{YELLOW_ASS}}}{words[-1]}"
        pop = "{\\fad(80,200)\\fscx75\\fscy75\\t(0,140,\\fscx104\\fscy104)\\t(140,220,\\fscx100\\fscy100)}"
        lines.append(f"Dialogue: 2,{_ass_time(start)},{_ass_time(end)},Dica,,0,0,0,,{pop}{' '.join(words)}")
    path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
    return path
