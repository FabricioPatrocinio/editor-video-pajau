from PIL import Image, ImageDraw

from highlights.export import cover_styles, covers


def test_cada_jogo_tem_o_estilo_do_seu_publico():
    assert cover_styles.profile("Devil May Cry 5")["nome"] == "acao_estilosa"
    assert cover_styles.profile("Onimusha: Way of the Sword")["nome"] == "samurai"
    assert cover_styles.profile("ELDEN RING Nightreign")["nome"] == "souls"
    assert cover_styles.profile("Minecraft")["nome"] == "geral"
    assert "SSS" in cover_styles.prompt("Devil May Cry 5")


def test_video_longo_olha_fotos_rapidas_espalhadas(tmp_path):
    """11 min de vídeo: no máximo ~160 fotos, pulando direto no segundo, de todos os trechos."""
    asked = []

    def snap(seconds, path):
        asked.append(seconds)
        Image.new("RGB", (32, 18), (int(seconds) % 255, 40, 40)).save(path)
        return path

    items = [{"start": 0.0, "end": 300.0}, {"start": 400.0, "end": 760.0}]
    frames = covers.quick_frames("video.mp4", items, tmp_path, snap=snap)
    assert 100 <= len(frames) <= 170
    assert {number for _, _, number in frames} == {0, 1}
    assert all(0 <= t < 300 or 400 <= t < 760 for t in asked)


def test_texto_vai_do_lado_oposto_ao_personagem():
    assert covers.text_side("esquerda", 0.3) == "direita"
    assert covers.text_side("direita", 0.7) == "esquerda"
    assert covers.text_side("direita", 0.3) == "direita"
    assert covers.text_side("baixo", 0.2) == "baixo"
