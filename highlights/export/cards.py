"""Título de capítulo no vídeo longo: quando a história muda de lugar ou de boss, o nome aparece na tela por uns
segundos ("TEMPLO KIYOMIZU-DERA", "SASAKI GANRYU"). Situa quem assiste e dá cara de vídeo montado, não de retalho."""
from __future__ import annotations

from pathlib import Path

START, END = 0.6, 3.4  # depois da transição entrar; some antes de cansar


def chapter_cards(rows: list[dict]) -> list[dict]:
    """Marca em "card" o nome do capítulo nos trechos em que ele muda. O gancho do começo (amostra) não conta e trecho
    curto demais para ler não recebe."""
    seen, out = "", []
    for row in rows:
        name = " ".join(str(row.get("chapter") or "").split())[:40]
        opening = row.get("kind") == "amostra"
        show = bool(name) and not opening and name.lower() != seen.lower() and \
            float(row["end"]) - float(row["start"]) >= END + 0.5
        out.append({**row, "card": name.upper() if show else ""})
        if show:  # trecho curto não conta: o título vai no próximo do mesmo capítulo
            seen = name
    return out


def card_ass(text: str, path: Path) -> Path:
    """O nome à esquerda, no terço de baixo (acima da legenda do jogo), entrando de lado e sumindo devagar."""
    from .shorts import YELLOW_ASS, _ass_time
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Capitulo,Anton,104,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,2,0,1,8,5,1,120,120,300,1
Style: Traco,Anton,104,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,1,120,120,300,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    slide = f"{{\\fad(250,450)\\move(60,780,120,780,0,350)\\an1}}"
    bar = f"{{\\fad(250,450)\\an1\\pos(124,668)\\c{YELLOW_ASS}\\p1}}m 0 0 l 170 0 170 12 0 12{{\\p0}}"
    lines = [f"Dialogue: 1,{_ass_time(START)},{_ass_time(END)},Traco,,0,0,0,,{bar}",
             f"Dialogue: 2,{_ass_time(START)},{_ass_time(END)},Capitulo,,0,0,0,,{slide}{text}"]
    path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
    return path
