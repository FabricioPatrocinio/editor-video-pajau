"""Música para o Short (#62): o BPM que faz os cortes e golpes caírem na batida."""
from highlights import music


def test_acha_o_ritmo_dos_cortes():
    beat = 60 / 128
    points = [0.3 + beat * n for n in (2, 6, 9, 13, 20)]
    found = music.fit(points)
    assert found["na_batida"] == 5 and found["total"] == 5
    period = 60 / found["bpm"]
    for t in points:  # cada corte cai numa batida da grade sugerida
        off = (t - found["inicio"]) / period
        assert abs(off - round(off)) * period <= music.CLOSE
    assert music.fit([1.0]) == {}


def test_sugestao_do_short_e_nada_no_video_longo():
    item = lambda s, e, **k: {"start": s, "end": e, "transition": "corte", "kind": "luta", **k}
    items = [item(0, 8), item(20, 30, effect="lenta", impact=25), item(40, 50, kind="boss_vitoria")]
    review = {"aspect": "9:16", "items": items}
    found = music.suggest(review, items)
    assert found["bpm"] and found["drop"] is not None and "épico" in found["clima"] and found["total"] >= 3
    assert music.suggest({**review, "aspect": "16:9"}, items) == {}
    assert "phonk" in music.suggest({**review, "estilo": True}, items)["buscar"]
