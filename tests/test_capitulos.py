"""Título de capítulo no vídeo longo (#42): o nome aparece quando o lugar ou o boss muda."""
import subprocess

from highlights.export.cards import chapter_cards
from highlights.export.ffmpeg import export_cuts
from highlights.models import Cut


def row(start, end, chapter, **extra):
    return {"start": start, "end": end, "chapter": chapter, **extra}


def test_titulo_so_quando_o_capitulo_muda():
    rows = chapter_cards([row(900, 906, "Sasaki", kind="amostra"), row(10, 40, "Templo"), row(50, 80, "templo"),
                          row(90, 92, "Floresta"), row(100, 130, "Floresta"), row(200, 230, "Sasaki", cinematic="encontro")])
    assert [r["card"] for r in rows] == ["", "TEMPLO", "", "", "FLORESTA", "SASAKI"]  # gancho e trecho curto não


def test_titulo_aparece_no_video(tmp_path):
    video = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:size=640x360:rate=30", "-t", "6",
                    str(video)], check=True)
    [clip] = export_cuts(video, [Cut(start=0.0, end=5.0, score=1)], tmp_path / "out", "16:9",
                         looks=[{"card": "TEMPLO KIYOMIZU-DERA"}])
    assert "TEMPLO KIYOMIZU-DERA" in (tmp_path / "out" / "clip_01_capitulo.ass").read_text(encoding="utf-8")

    def light(at):
        frame = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(clip), "-frames:v", "1", "-vf",
                                "scale=64:36", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
        return max(frame)
    assert light(2.0) > 150 and light(4.5) < 40  # aparece e depois some
