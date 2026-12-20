"""Provocações na fala, capa de Short que acha o assunto e Short que herda o que a pessoa salvou."""
from PIL import Image, ImageDraw

from highlights.analysis import taunts
from highlights.export import covers


def test_acha_provocacao_em_ingles_e_traduzida():
    assert taunts.find("[t=3.0] You're not worthy as my opponent! [t=5.1] Scum.") == [
        "you're not worthy", "not worthy as my opponent", "scum"]
    assert taunts.find("Eu perdi! É tudo isso?") == ["e tudo isso"]
    assert taunts.find("Vamos lá, acabouse") == [] and taunts.find(None) == []


def test_capa_de_short_segue_o_assunto_e_poe_o_texto_longe_dele(tmp_path):
    frame = tmp_path / "cena.jpg"
    image = Image.new("RGB", (1920, 1080), (40, 40, 40))
    draw = ImageDraw.Draw(image)
    for x in range(1250, 1500, 12):  # o "personagem": listras coloridas na direita, embaixo
        draw.rectangle((x, 620, x + 5, 940), fill=(30, 140, 255))
    draw.rectangle((0, 0, 1920, 60), fill=(255, 255, 255))  # interface no alto: fica fora do recorte
    image.save(frame)
    found = covers.subject(frame, "9:16")
    assert 0.62 < found["focus"] < 0.75 and found["level"] == "alto"
    path = covers.render_cover(frame, "VERGIL *SSS*", tmp_path / "capa.jpg", "9:16", focus=found["focus"])
    with Image.open(path) as cover:
        assert cover.size == (1080, 1920)
        top = cover.crop((0, 0, 1080, 40)).convert("L")
        assert top.getextrema()[1] < 200  # a faixa branca da interface não entrou


def test_short_sem_configuracao_usa_a_salva(monkeypatch, tmp_path):
    from highlights.export import shorts
    monkeypatch.setattr(shorts, "load_settings", lambda: {**shorts.DEFAULTS, "zoom": 80.0})
    seen = {}

    def fake_export(*args, **kwargs):
        seen["shorts"] = kwargs.get("shorts") if "shorts" in kwargs else args[4]
        raise SystemExit

    import highlights.export.ffmpeg as ffmpeg
    monkeypatch.setattr(ffmpeg, "export_cuts", fake_export)
    (tmp_path / "project.json").write_text('{"video_path": "x.mp4"}', encoding="utf-8")
    from highlights.pipeline import export_plan
    try:
        export_plan(tmp_path, [{"start": 1, "end": 5}], "9:16", shorts={})
    except SystemExit:
        pass
    assert seen["shorts"]["zoom"] == 80.0
