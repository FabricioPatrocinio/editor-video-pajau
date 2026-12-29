"""O jurado do Short pronto (ai/jury.py): reprovado não sai sozinho, mas a pessoa manda."""
import json

import pytest

from highlights import youtube
from highlights.ai import jury

GOOD = {"acontece": "o chefe cai", "promessa": "o chefe caindo", "motivo": "queda clara", "promessa_visivel": True,
        "legivel": True, "recompensa": True, "nota": 4, "aprovado": True, "uso": ""}
BAD = {**GOOD, "promessa": "o rank SSS", "motivo": "o rank fica fora da tela", "promessa_visivel": False,
       "recompensa": False, "nota": 2, "aprovado": False}


@pytest.fixture
def cut(tmp_path, monkeypatch):
    monkeypatch.setenv("PAJAU_JURADO", "1")
    (tmp_path / "v.mp4").write_bytes(b"x")
    (tmp_path / "resultado.json").write_text(json.dumps({"video": str(tmp_path / "v.mp4")}), encoding="utf-8")
    return tmp_path


def test_dois_defeitos_ou_nota_baixa_reprovam():
    assert jury.approved(GOOD)
    assert jury.approved({**GOOD, "legivel": False, "nota": 3})
    assert not jury.approved({**GOOD, "legivel": False, "recompensa": False})
    assert not jury.approved({**GOOD, "nota": 2})


def test_guarda_o_parecer_e_pergunta_de_novo_se_o_titulo_mudar(cut, monkeypatch):
    asked = []
    monkeypatch.setattr(jury, "judge", lambda video, title: asked.append(title) or dict(GOOD))
    for title in ("A", "A", "B"):
        assert jury.verdict_for(cut, cut / "v.mp4", title)["aprovado"]
    assert asked == ["A", "B"]


def test_reprovado_nao_e_enviado_mas_o_clique_da_pessoa_vale(cut, monkeypatch):
    sent = []
    monkeypatch.setattr(jury, "judge", lambda video, title: dict(BAD))
    monkeypatch.setattr(youtube, "upload", lambda *a, **k: sent.append(1) or "abc")
    with pytest.raises(jury.Refused, match="rank SSS"):
        youtube.publish(cut, "a", "T", "", True, [], None, "privado")
    assert not sent
    youtube.publish(cut, "a", "T", "", True, [], None, "privado", by_hand=True)
    assert sent == [1]


def test_video_longo_tambem_passa_pelo_jurado(cut, monkeypatch):
    monkeypatch.setattr(jury, "judge", lambda video, title: dict(BAD))
    monkeypatch.setattr(youtube, "upload", lambda *a, **k: pytest.fail("não devia enviar"))
    with pytest.raises(jury.Refused):
        youtube.publish(cut, "a", "T", "", False, [], None, "privado")


def test_sem_contexto_conta_como_defeito():
    assert jury.approved({**GOOD, "contexto": False})
    assert not jury.approved({**GOOD, "contexto": False, "recompensa": False})


def test_quem_apanhou_demais_e_reprovado_e_ouve_para_repetir_a_missao(cut, monkeypatch):
    monkeypatch.setattr(jury, "judge", lambda video, title: dict(GOOD))
    monkeypatch.setattr(jury, "fight", lambda folder: {"perdida": 1.64, "fim": 0.38, "segundos": 300})
    with pytest.raises(jury.Refused, match="1,6 barras de vida.*jogue esta missão de novo"):
        jury.require(cut, cut / "v.mp4", "Urizen")
    monkeypatch.setattr(jury, "fight", lambda folder: {"perdida": 0.4, "fim": 0.9, "segundos": 300})
    jury.require(cut, cut / "v.mp4", "Outro")


def test_parecer_de_criterio_antigo_e_refeito(cut, monkeypatch):
    (cut / jury.FILE).write_text(json.dumps({**GOOD, "video": "v.mp4", "titulo": "T"}), encoding="utf-8")
    monkeypatch.setattr(jury, "judge", lambda video, title: dict(BAD))
    assert not jury.verdict_for(cut, cut / "v.mp4", "T")["aprovado"]


def test_barra_de_outra_live_do_mesmo_jogo(tmp_path):
    for live, game in (("a", "DMC5"), ("b", "onimusha"), ("c", "dmc5")):
        (tmp_path / live / "cortes" / "01").mkdir(parents=True)
        (tmp_path / live / "cortes" / "01" / "pedido.json").write_text(json.dumps({"jogo": game}), encoding="utf-8")
    (tmp_path / "a" / "barra.json").write_text('{"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.01}', encoding="utf-8")
    assert jury._bar(tmp_path / "c", "dmc5")["x"] == 0.1
    assert jury._bar(tmp_path / "b", "onimusha") is None


def _series(*parts):
    """(segundos, vida) em sequência, uma leitura a cada 2 s."""
    found, now = [], 0
    for seconds, life in parts:
        for _ in range(seconds // 2):
            found.append((float(now), float(life)))
            now += 2
    return found


def test_vida_perdida_conta_so_a_luta_que_venceu():
    from highlights.analysis import health
    # Tentativa que morreu, tela preta, a barra volta enchendo, e a que venceu: 100 → 40, cura até 80, → 20.
    series = _series((20, 100), (10, 30), (20, 0), (2, 30), (20, 100), (20, 40), (20, 80), (20, 20))
    found = health.beaten(series, 46.0)
    assert found["perdida"] == pytest.approx(1.2) and found["fim"] == 0.2
    flash = _series((20, 100), (2, 40), (20, 100))  # clarão num quadro só não é golpe
    assert health.beaten(flash, 0.0)["perdida"] == 0
    assert health.beaten(_series((10, 100), (60, 0)), 0.0) is None


def test_vida_soma_as_duas_fileiras_da_mesma_cor():
    import numpy as np
    from highlights.analysis import health
    frame = np.zeros((1, 48, health.SAMPLE_W, 3), np.uint8)
    frame[:, 17:23, :300] = (40, 220, 120)
    assert health.life_total(frame)[0] == 300
    frame[:, 34:40, :100] = (40, 220, 120)
    assert health.life_total(frame)[0] == 400
    frame[:, 2:8, :200] = (40, 120, 230)  # a barra azul do especial não é vida
    assert health.life_total(frame)[0] == 400


def test_se_a_ia_falha_avisa_e_nao_trava(cut, monkeypatch):
    def broken(video, title):
        raise RuntimeError("sem resposta")
    monkeypatch.setattr(jury, "judge", broken)
    jury.require(cut, cut / "v.mp4", "T")
    assert "não conseguiu" in jury.note(jury.verdict_for(cut, cut / "v.mp4", "T"))
    assert not (cut / jury.FILE).exists()


@pytest.mark.parametrize("verdict, goes", [(BAD, False), (GOOD, True)])
def test_publicar_sozinho_reprovado_nao_vai_nem_para_o_tiktok(cut, monkeypatch, verdict, goes):
    from highlights.web import app as web
    went = []
    monkeypatch.setattr(jury, "judge", lambda video, title: dict(verdict))
    monkeypatch.setattr(web, "load_review", lambda folder: {"aspect": "9:16", "items": [], "kept": [], "publication": {"titles": ["T"]}})
    monkeypatch.setattr(web, "_tiktok_goes", lambda folder: True)
    monkeypatch.setattr(web, "_publish_youtube_alone", lambda *a: went.append("youtube"))
    monkeypatch.setattr(web.tiktok, "send", lambda *a: went.append("tiktok"))
    web._publish_alone(cut, lambda f, t: None)
    assert went == (["youtube", "tiktok"] if goes else [])
    assert goes or "Jurado" in youtube.read_result(cut)["youtube"]["erro"]
