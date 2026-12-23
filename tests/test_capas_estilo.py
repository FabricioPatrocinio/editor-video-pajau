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


def test_cor_da_capa_roda_e_nao_repete_as_duas_ultimas(tmp_path, monkeypatch):
    """#64: 6 capas seguidas do mesmo jogo, sem IA e com IA teimando no vermelho: nenhuma repete as 2 anteriores."""
    import json
    output = tmp_path / "output"
    monkeypatch.setattr(covers, "sharpest_near", lambda video, seconds, items, window: seconds)
    monkeypatch.setattr(covers, "subject", lambda frame, aspect, video=None, seconds=None: {"focus": 0.5, "level": "alto"})

    def grab(video, seconds, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (640, 360), (90, 90, 90)).save(path)  # fundo neutro: toda cor é legível
        return path
    monkeypatch.setattr(covers, "grab_frame", grab)
    items = [{"start": 0.0, "end": 10.0}]
    shown = []
    for n in range(6):
        ideas = [{"time": 5, "text": "UM *CORTE*", "color": "vermelho"}] if n % 2 else []
        folder = output / f"corte-{n}" / "capas"
        made = covers.make_covers("live.mp4", ideas or [{"time": 5, "text": "UM *CORTE*"}], items, folder, "9:16",
                                  game="Onimusha: Way of the Sword")
        data = json.loads((folder / "capas.json").read_text(encoding="utf-8"))
        data["feita"] = f"2026-12-23T10:00:{n:02d}"  # mesma segunda no relógio: a ordem vem daqui
        (folder / "capas.json").write_text(json.dumps(data), encoding="utf-8")
        shown.append(made[0]["shown"])
    assert shown[0] != "vermelho"  # vermelho deixou de ser o padrão em Onimusha
    for n in range(2, 6):
        assert shown[n] not in shown[n - 2:n], shown


def test_capa_de_outro_jogo_nao_entra_no_rodizio(tmp_path):
    import json
    output = tmp_path / "output"
    for name, game, color in (("a", "Devil May Cry 5", "amarelo"), ("b", "Onimusha", "laranja")):
        folder = output / name / "capas"
        folder.mkdir(parents=True)
        (folder / "capas.json").write_text(json.dumps({"aspect": "9:16", "jogo": game, "feita": "2026-12-23T10:00:00",
                                                       "covers": [{"text": "X", "color": color}]}), encoding="utf-8")
    assert covers.recent_colors(output / "novo" / "capas", "onimusha", "9:16") == ["laranja"]
    assert cover_styles.next_color("Onimusha", ["laranja", "amarelo"]) == "ciano"


def test_readable_evita_as_cores_recentes_quando_troca():
    fire = Image.new("RGB", (100, 50), (230, 40, 20))
    free = covers.readable("vermelho", fire)
    assert free != "vermelho"
    assert covers.readable("vermelho", fire, avoid=[free]) not in ("vermelho", free)
