from PIL import Image, ImageDraw

from highlights.export import cover_styles, covers


def test_cada_jogo_tem_o_estilo_do_seu_publico():
    assert cover_styles.profile("Devil May Cry 5")["nome"] == "acao_estilosa"
    assert cover_styles.profile("Onimusha: Way of the Sword")["nome"] == "samurai"
    assert cover_styles.profile("ELDEN RING Nightreign")["nome"] == "souls"
    assert cover_styles.profile("Minecraft")["nome"] == "geral"
    assert "SSS" in cover_styles.prompt("Devil May Cry 5")


def test_video_longo_so_olha_de_perto_os_picos(tmp_path):
    """11 min de vídeo: uma foto a cada poucos segundos, e só os instantes fortes viram janelas de 4 s."""
    def snap(seconds, path):
        image = Image.new("RGB", (320, 180), (40, 40, 40))
        if 400 <= seconds <= 412 or 610 <= seconds <= 618:  # dois momentos de ação: cor forte que muda
            draw = ImageDraw.Draw(image)
            x = int(seconds * 37) % 240
            draw.rectangle((x, 40, x + 80, 140), fill=(255, 40 + int(seconds) % 200, 0))
            draw.line((0, 0, 320, 180), fill=(0, 220, 255), width=6)
        image.save(path)
        return path

    items = [{"start": 0.0, "end": 660.0, "kind": "jogada_habilidosa"}]
    windows = covers.peak_windows("video.mp4", items, tmp_path, windows=2, snap=snap)
    assert len(windows) == 2 and all(b - a == 4.0 for a, b in windows)
    centers = sorted((a + b) / 2 for a, b in windows)
    assert 395 <= centers[0] <= 415 and 605 <= centers[1] <= 620
    assert not list(tmp_path.glob("olhar-*.jpg"))  # as fotos do olhar rápido não ficam
