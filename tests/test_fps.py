import json
import subprocess

from highlights.pipeline import export_plan


def _fps(path):
    return subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
                           "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout.strip()


def test_transicao_mantem_60_fps_e_limita_acima_disso(tmp_path):
    items = [dict(start=0, end=2, transition="corte"), dict(start=3, end=5, transition="fade")]
    for rate, expected in ((60, "60/1"), (120, "60/1")):
        video = tmp_path / f"live{rate}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=320x180:rate={rate}",
                        "-f", "lavfi", "-i", "sine", "-t", "6", str(video)], check=True)
        (tmp_path / "project.json").write_text(json.dumps({"video_path": str(video)}))
        assert _fps(export_plan(tmp_path, items, "16:9")) == expected
