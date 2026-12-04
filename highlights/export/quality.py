"""Tamanho e compressão do vídeo. Tudo sai em 1440p, no fps da gravação (até 60).

1440p mesmo quando a gravação é menor: o YouTube dá mais qualidade a quem envia nesse tamanho."""
HEIGHT = 1440                 # vídeo horizontal
SHORT_SIZE = (1440, 2560)     # Short

# yuv420p sempre: sem isso as transições deixavam o vídeo em 4:4:4, que muito celular e TV não toca.
_COMMON = ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "320k"]
FINAL = [*_COMMON, "-crf", "18", "-maxrate", "50M", "-bufsize", "100M"]
# Trecho que ainda vai ser juntado com transições: quase sem perda, porque vai ser comprimido de novo.
DRAFT = [*_COMMON, "-crf", "14"]


def wide_size(width: int, height: int) -> tuple[int, int]:
    return round(width * HEIGHT / height / 2) * 2, HEIGHT
