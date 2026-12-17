"""#48: o golpe final do boss pela barra de vida dele, e o corte que não acaba antes."""
import json

from highlights import montage
from highlights.analysis import boss, health

FPS = health.FPS


def series(parts):
    """parts: [(segundos, valor)] em sequência, a 8 leituras por segundo."""
    out, t = [], 100.0
    for seconds, value in parts:
        for _ in range(int(seconds * FPS)):
            out.append((round(t, 3), value))
            t += 1 / FPS
    return out


def test_queda_do_boss_e_nao_escuro_nem_morte():
    # Como o Grande Nue (11/12): escuro de golpe especial (3,5 s), morte do jogador (12,8 s) e o golpe final.
    assert boss.fall(series([(10, 0.6), (3.5, 0.0), (5, 0.5), (25, 0.0)]), []) == 118.5
    assert boss.fall(series([(10, 0.6), (13, 0.0), (5, 1.0)]), []) is None  # voltou
    assert boss.fall(series([(10, 0.6), (30, 0.0)]), [110.0]) is None  # sumiu porque o jogador morreu
    assert boss.fall(series([(10, 0.6), (8, 0.0)]), []) is None  # a medição acabou antes de dar para saber
    assert boss.fall(series([(30, 0.0)]), []) is None  # nunca apareceu: não há boss


def test_corte_vai_ate_o_golpe_final():
    clean = [{"id": "a", "start": 1997.4, "end": 2006.6}, {"id": "b", "start": 2008.05, "end": 2020.5, "kind": "boss"}]
    out, notes = montage.after_fall(clean, [2020.88], [])
    assert out[1]["end"] == 2023.38 and out[0]["end"] == 2006.6 and notes
    assert montage.after_fall(clean, [2020.88], [(2021.0, 2022.0, "morte")])[0][1]["end"] == 2020.5  # proibido no meio
    assert montage.after_fall(clean, [2040.0], [])[0] == clean  # longe do fim: é outra coisa
    later = [{"id": "b", "start": 2008.0, "end": 2030.0}]
    assert montage.after_fall(later, [2020.88], [])[0] == later  # já vai além: nunca corta


def test_mede_uma_vez_e_guarda(tmp_path, monkeypatch):
    (tmp_path / boss.FILE).write_text(json.dumps({"x": 0.34, "y": 0.048, "w": 0.32, "h": 0.011, "v": boss.VERSION, "medidas": {}}))
    calls = []

    def measure(video, start, end, box):
        calls.append((start, end))
        return series([(10, 0.6), (25, 0.0)])

    monkeypatch.setattr(health, "measure_fill", measure)
    items = [{"start": 130.0, "end": 140.0}]
    assert boss.falls("v.mp4", tmp_path, items, [], []) == [110.0]
    assert boss.falls("v.mp4", tmp_path, items, [], []) == [110.0] and len(calls) == 1


def test_ia_procura_poucas_vezes_por_live(tmp_path, monkeypatch):
    import highlights.ai.hud as hud
    monkeypatch.setattr(boss.subprocess, "run", lambda *a, **k: None)
    asked = []
    monkeypatch.setattr(hud, "locate_boss_bar", lambda frame: (asked.append(frame), (None, "uso"))[1])
    for _ in range(5):
        assert boss.falls("v.mp4", tmp_path, [{"start": 1.0, "end": 9.0}], [], []) == []
    assert len(asked) == boss.TRIES


def test_menu_da_cor_da_barra_nao_e_queda():
    """16/12: a barra fina (postura) e o menu do mapa viraram "boss caiu" em cenas sem boss nenhum."""
    assert boss.fall(series([(15, 0.0), (3, 0.5), (25, 0.0)]), []) is None
    # E depois do falso, a queda de verdade ainda é achada.
    assert boss.fall(series([(15, 0.0), (3, 0.5), (20, 0.0), (20, 0.6), (20, 0.0)]), []) == 158.0


def test_fica_com_a_barra_mais_grossa(tmp_path, monkeypatch):
    thin = {"x": 0.34, "y": 0.065, "w": 0.16, "h": 0.008}
    thick = {"x": 0.34, "y": 0.047, "w": 0.16, "h": 0.0124}
    monkeypatch.setattr(health, "stripes", lambda *a: [thin, thick])
    (tmp_path / boss.FILE).write_text(json.dumps({**thin, "medidas": {"1.0-2.0": 336.5}}))  # guardada pela versão anterior
    assert boss.find_box("v.mp4", tmp_path, [{"start": 10.0, "end": 50.0}], []) == thick
    saved = json.loads((tmp_path / boss.FILE).read_text())
    assert saved["h"] == thick["h"] and saved["medidas"] == {}  # as medições da barra errada não valem


def test_cenario_vermelho_numa_foto_nao_estraga_a_barra_da_ia(monkeypatch):
    """16/12, Dohatsu: um bloco de cenário da mesma cor, numa foto só, virou a "barra mais grossa"."""
    rough = {"x": 0.341, "y": 0.0465, "w": 0.315, "h": 0.0137}
    left = iter([0.2, 0.18, 0.15, 0.12, 0.1, 0.08, 0.05])  # a vida que resta encolhe: a largura não é a da barra

    def stripes(video, times, box):
        bars = [{**rough, "w": next(left)}]
        return [{"x": 0.262, "y": 0.012, "w": 0.228, "h": 0.049}, *bars] if times[0] < 20 else bars
    monkeypatch.setattr(health, "stripes", stripes)
    assert boss._life("v.mp4", {"start": 10, "end": 50}, rough) == rough


def test_barra_da_versao_que_errava_e_procurada_de_novo(tmp_path, monkeypatch):
    (tmp_path / boss.FILE).write_text(json.dumps({"x": 0.27, "y": 0.01, "w": 0.15, "h": 0.035, "v": 2, "medidas": {}}))
    right = {"x": 0.34, "y": 0.047, "w": 0.31, "h": 0.0137}
    monkeypatch.setattr("highlights.ai.hud.locate_boss_bar", lambda frame: (right, "uso"))
    monkeypatch.setattr(boss.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(health, "stripes", lambda *a: [])
    assert boss.find_box("v.mp4", tmp_path, [{"start": 10.0, "end": 50.0}], []) == right
