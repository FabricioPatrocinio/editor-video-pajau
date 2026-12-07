"""Tamanho e compressão do vídeo. Tudo sai em 1440p, no fps da gravação (até 60).

1440p mesmo quando a gravação é menor: o YouTube dá mais qualidade a quem envia nesse tamanho."""
HEIGHT = 1440                 # vídeo horizontal
SHORT_SIZE = (1440, 2560)     # Short

# yuv420p sempre: sem isso as transições deixavam o vídeo em 4:4:4, que muito celular e TV não toca.
_COMMON = ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "320k"]
FINAL = [*_COMMON, "-crf", "18", "-maxrate", "50M", "-bufsize", "100M"]
# Trecho que ainda vai ser juntado com transições: quase sem perda, porque vai ser comprimido de novo.
DRAFT = [*_COMMON, "-crf", "14"]


def source_label(video) -> str:
    """"1440p 60FPS" quando a gravação é mesmo 1440p (ou mais) a 60 fps; senão vazio. Vídeo de 1080p esticado
    não ganha a etiqueta: o título prometeria o que o vídeo não entrega."""
    import json
    import shutil
    import subprocess
    try:
        raw = subprocess.run([shutil.which("ffprobe") or "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=height,avg_frame_rate", "-of", "json", str(video)], capture_output=True, text=True).stdout
        stream = json.loads(raw)["streams"][0]
        top, bottom = (float(n) for n in stream["avg_frame_rate"].split("/"))
        fps, height = top / bottom if bottom else 0.0, int(stream["height"])
    except (OSError, ValueError, KeyError, IndexError):
        return ""
    return "1440p 60FPS" if height >= HEIGHT and fps >= 59 else ""


def wide_size(width: int, height: int) -> tuple[int, int]:
    return round(width * HEIGHT / height / 2) * 2, HEIGHT
