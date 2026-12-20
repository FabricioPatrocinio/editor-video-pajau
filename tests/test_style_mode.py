from highlights import pipeline
from highlights.ai import intent
from highlights.analysis import boss
from highlights.export.covers import render_cover


def test_modo_estilo_liga_o_limpo_e_respeita_o_que_foi_pedido():
    sheet = intent.apply_style(intent.clean({"modo_estilo": True, "legenda": "sim"}))
    assert sheet["proibir"] == ["golpe sofrido", "morte"] and sheet["transicoes"] == ["corte"]
    assert (sheet["gancho"], sheet["zoom_reacoes"], sheet["legenda"], sheet["cinematicas"]) == ("nao", "nao", "sim", ["nenhuma"])
    assert "MODO ESTILO" in intent.for_planner(sheet) and "⚔️ modo estilo" in intent.chips(sheet, "16:9", 480)
    common = intent.clean({"legenda": "sim"})
    assert intent.apply_style(common) == common  # vídeo comum continua igual
    assert not intent.apply_style(intent.clean({"modo_estilo": True, "inteiro": True}))["proibir"]


def bar(points):
    """Barra lida 4 vezes por segundo, em linha reta entre os pontos (segundo, vida)."""
    series = []
    for (a, high), (b, low) in zip(points, points[1:]):
        steps = int((b - a) * 4)
        series += [(a + n / 4, high + (low - high) * n / steps) for n in range(steps)]
    return series


def test_dominio_acha_onde_o_boss_mais_perdeu_vida_sem_golpe_sofrido():
    series = bar([(0, 1.0), (30, 0.98), (45, 0.70), (60, 0.69), (75, 0.40), (100, 0.39)])
    found = boss.dominance(series, [(62, 66)])
    assert found[0]["start"] >= 28 and found[0]["end"] <= 50 and found[0]["tirou"] > 0.2
    assert not any(w["start"] < 66 and w["end"] > 62 for w in found)
    assert boss.dominance(bar([(0, 1.0), (60, 0.99)]), []) == []
    assert boss.dominance(bar([(0, 0.2), (10, 1.0), (30, 1.0)]), []) == []  # a barra encheu: outra fase


def test_video_do_modo_estilo_sai_sem_nome_na_tela(tmp_path, monkeypatch):
    (tmp_path / "project.json").write_text('{"video_path": "v.mp4"}')
    seen = []
    monkeypatch.setattr("highlights.export.ffmpeg.export_cuts", lambda *a, looks, **k: seen.append(looks) or [])
    monkeypatch.setattr("highlights.export.transitions.join_with_transitions", lambda clips, t, path: path)
    row = {"start": 0, "end": 20, "chapter": "Templo"}
    pipeline.export_plan(tmp_path, [row], "16:9", titles=False)
    pipeline.export_plan(tmp_path, [row], "16:9")
    assert "card" not in seen[0][0] and seen[1][0]["card"] == "TEMPLO"


def test_capa_sem_texto_e_so_a_imagem(tmp_path):
    from PIL import Image, ImageChops, ImageStat
    frame = tmp_path / "cena.jpg"
    Image.new("RGB", (1280, 720), (120, 120, 120)).save(frame)
    corners = {}
    for name, text in (("limpa", ""), ("texto", "CAIU")):
        path = render_cover(frame, text, tmp_path / f"{name}.jpg", "9:16", game="Onimusha")
        top = Image.open(path).convert("L")
        corners[name] = ImageStat.Stat(top.crop((0, 0, top.width, int(top.height * 0.33)))).stddev[0]  # onde iria o texto
    assert corners["limpa"] < corners["texto"] / 2


def test_capas_do_modo_estilo(tmp_path, monkeypatch):
    (tmp_path / "project.json").write_text('{"video_path": "v.mp4"}')
    monkeypatch.setenv("PAJAU_CAPA_IA", "false")
    monkeypatch.setattr("highlights.export.covers.make_covers", lambda video, ideas, *a: ideas)
    ideas = pipeline.make_publication_covers(tmp_path, {"covers": [{"time": 3, "text": "Oi"}]}, [{"start": 0, "end": 9}], "16:9",
                                             textless=True)
    assert ideas == [{"time": 3, "text": ""}]


def test_luta_de_boss_recebe_o_dominio_medido(tmp_path, monkeypatch):
    from highlights.ai.plan import Candidate
    (tmp_path / "project.json").write_text('{"video_path": "v.mp4"}')
    asked = []
    monkeypatch.setattr(boss, "dominate", lambda video, live, spans, banned, notes: asked.append(spans) or [
        {"start": 20.0, "end": 45.0, "tirou": 0.25}])
    fight, common = (Candidate(id=n, start=a, end=b, score=1, previews=[], description=d) for n, a, b, d in
                     (("a", 10, 90, "Boss: Benkei, 4ª tentativa"), ("b", 100, 150, "Pátio com soldados")))
    pipeline._mark_dominance(tmp_path, [fight, common], [(50, 52, "golpe sofrido")], [])
    assert asked == [[(10, 90)]] and "tirou 25% da vida" in fight.description and "DOMÍNIO" not in common.description
