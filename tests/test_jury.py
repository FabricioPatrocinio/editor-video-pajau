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


def test_video_longo_nao_passa_pelo_jurado(cut, monkeypatch):
    monkeypatch.setattr(jury, "judge", lambda *a: pytest.fail("não devia perguntar"))
    monkeypatch.setattr(youtube, "upload", lambda *a, **k: "abc")
    assert youtube.publish(cut, "a", "T", "", False, [], None, "privado")["id"] == "abc"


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
