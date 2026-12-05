import json
from dataclasses import replace
import subprocess

import pytest

from highlights.analysis import health, rules
from highlights.ai.plan import Candidate, PlanItem, ReviewPlan

BAR = {"x": 0.05, "y": 0.9, "w": 0.25, "h": 0.04}


@pytest.mark.parametrize("avoid, request_text, expected", [
    ("mortes, golpes sofridos", "", {"golpe sofrido", "morte"}),
    ("", "brigas contra monstros normais, não quero cena eu tomando dano ou morrendo", {"golpe sofrido", "morte"}),
    ("", "só as vitórias, sem as mortes", {"morte"}),
    ("", "pegue as mortes mais engraçadas", set()),
    ("", "momentos em que causo muito dano no boss", set()),
])
def test_entende_o_que_o_pedido_proibe(avoid, request_text, expected):
    assert rules.wanted(avoid, request_text) == expected


def test_barra_que_some_nao_e_morte():
    series = lambda *values: [(i * 0.25, v) for i, v in enumerate(values)]
    assert health.events(series(.9, .9, 0, 0, 0, 0, 0, 0, 0, 0, .9, .9)) == {"golpes": [], "perdas": [], "mortes": []}
    hits = health.events(series(1, 1, 1, 1, .9, .8, .7, .7, .7, .7))["golpes"]
    assert len(hits) == 1 and 0.75 <= hits[0] <= 1.5
    assert health.events(series(*[.2] * 10, *[0] * 12, *[1] * 6))["mortes"] == [2.5]      # vida baixa, some e renasce cheia
    assert health.events(series(*[.88] * 10, .03, *[0] * 12, *[.88] * 6))["mortes"] == []  # golpe especial apaga a barra


def test_corta_o_proibido_e_descarta_sobras():
    items = [{"start": 0.0, "end": 20.0, "transition": "fade", "chapter": "A"}]
    clean, removed = rules.enforce(items, [(9.0, 11.0, "golpe sofrido"), (13.0, 14.0, "tela preta")])
    assert [(i["start"], i["end"], i["transition"]) for i in clean] == [(0.0, 9.0, "fade"), (14.0, 20.0, "corte")]
    assert len(removed) == 2  # o pedaço 11–13 tem 2 s e não serve


@pytest.fixture()
def live(tmp_path):
    """20 s de 'jogo' com barra de vida: cai de 100% para 60% aos 8 s; tela preta de 14 a 15 s."""
    video = tmp_path / "live.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x406080:s=640x360:r=20", "-vf",
                    "drawbox=x=32:y=324:w=160:h=14:color=black:t=fill,"
                    "drawbox=x=32:y=324:w=160:h=14:color=0xd0a030:t=fill:enable='lt(t,8)',"
                    "drawbox=x=32:y=324:w=96:h=14:color=0xd0a030:t=fill:enable='gte(t,8)',"
                    "drawbox=x=0:y=0:w=640:h=360:color=black:t=fill:enable='between(t,14,15)'",
                    "-t", "20", str(video)], check=True)
    (tmp_path / "project.json").write_text(json.dumps({"video_path": str(video)}))
    (tmp_path / "barra.json").write_text(json.dumps(BAR))
    return tmp_path


def test_plano_da_ia_que_desobedece_e_corrigido(live, monkeypatch):
    """A IA aprova o trecho inteiro, com golpe e tela preta: o plano final sai sem os dois."""
    from highlights import pipeline
    seen = []

    def disobedient(candidates, *args, **kwargs):
        seen.extend(candidates[0].forbidden)
        return ReviewPlan([PlanItem("a", 0.0, 20.0, True, "luta", 1.0, "luta")], [], "", "teste", "")

    monkeypatch.setattr(pipeline, "build_review_plan", disobedient)
    monkeypatch.setattr(pipeline, "log_run", lambda *a, **k: None)
    monkeypatch.setenv("PAJAU_FISCAL", "false")
    plan = pipeline.plan_with_ai(live, [Candidate("a", 0.0, 20.0, 1.0, [])], "lutas sem tomar dano", "", 45, "9:16")
    assert {e["motivo"] for e in seen} == {"golpe sofrido", "tela preta"}  # a IA foi avisada antes
    for item in plan.items:
        assert item.end <= 8.0 or item.start >= 8.0            # nada atravessa o golpe
        assert item.end <= 14.0 or item.start >= 15.0          # nem a tela preta
    assert {r["tipo"] for r in plan.removed} == {"golpe sofrido", "tela preta"}


def test_sem_proibicao_de_dano_so_tira_tela_preta(live):
    ranges, notes = rules.measure(live, live / "live.mp4", [(0.0, 20.0)], set())
    assert [kind for *_, kind in ranges] == ["tela preta"] and not notes


def test_caixa_curta_ainda_ve_golpe_com_a_vida_alta(live):
    """A barra foi achada com a vida pela metade: a queda de 100% para 60% não pode passar batida."""
    short = {**BAR, "w": 0.15}
    hits = health.events(health.measure_fill(live / "live.mp4", 0, 13, short))["golpes"]
    assert len(hits) == 1 and abs(hits[0] - 8) < 0.5


def test_tela_preta_pedida_nao_e_cortada(live):
    assert rules.asks_for_black("no final a ultimate em que a tela fica preta")
    assert not rules.asks_for_black("sem tela preta") and not rules.asks_for_black("melhores lutas")
    assert rules.measure(live, live / "live.mp4", [(0.0, 20.0)], set(), keep_black=True)[0] == []


def test_fiscal_corta_o_que_a_barra_nao_mostra_e_reserva_repoe(live, monkeypatch):
    from highlights import pipeline
    from highlights.ai import check
    item = lambda a, b: PlanItem("a", a, b, True, "x", 1.0, "luta")
    monkeypatch.setattr(pipeline, "build_review_plan", lambda *a, **k: ReviewPlan(
        [item(0, 7), item(16, 20)], [], "", "t", "", reserves=[item(10, 13.5)]))
    monkeypatch.setattr(pipeline, "log_run", lambda *a, **k: None)
    monkeypatch.setattr(check, "inspect", lambda video, windows, *a: ({"abertura": None, "final": None, "achados": [
        {"tipo": "golpe sofrido", "de": 3.0, "ate": 6.8, "o_que": "arremessado"}]}, "uso"))
    plan = pipeline.plan_with_ai(live, [Candidate("a", 0.0, 20.0, 1.0, [])], "luta", "golpes sofridos", 20, "9:16")
    # 0–7 foi todo cortado (sobra curta); a reserva entra antes do final, que fica no lugar e com transição viva.
    assert [(i.start, i.end) for i in plan.items] == [(10, 13.5), (16, 20)] and not plan.reserves
    assert plan.items[1].transition == "zoom" and plan.removed[0]["tipo"] == "golpe sofrido"
    # Sem proibir nada, apanhar faz parte da história: o mesmo achado não corta.
    plan = pipeline.plan_with_ai(live, [Candidate("a", 0.0, 20.0, 1.0, [])], "luta", "", 20, "9:16")
    assert [(i.start, i.end) for i in plan.items] == [(0, 13.85), (16, 20)] and not plan.removed  # a cena corre até a tela preta


def test_relogio_das_fotos(tmp_path):
    """A foto marcada como segundo t tem que mostrar o segundo t (antes mostrava t + metade do intervalo)."""
    from PIL import Image
    from highlights.analysis.frames import sample_frames
    video = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=64x36:r=20", "-vf",
                    "format=gray,geq=lum='20+10*floor(T)'", "-t", "20", str(video)], check=True)
    for t, photo in sample_frames(video, tmp_path / "f", 4):
        assert abs(Image.open(photo).convert("L").getpixel((30, 10)) - (20 + 10 * t)) <= 5


def test_sem_dano_so_com_a_luta_inteira_limpa(live):
    """Antes dos 8 s não há golpe: pode dizer "sem tomar dano". No trecho que tem o golpe, não."""
    rules.measure(live, live / "live.mp4", [(0.0, 6.5), (0.0, 20.0)], set())
    assert rules.feats(live, [(0.0, 6.5)]) == {"sem tomar dano": True, "sem morrer": True}
    assert rules.feats(live, [(0.0, 20.0)])["sem tomar dano"] is False
    assert rules.feats(live, [(5.0, 9.0)])["sem tomar dano"] is None  # não medido


@pytest.fixture()
def saving(tmp_path):
    """20 s de ação com o personagem parado no save de 8 a 14 s."""
    video = tmp_path / "live.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=20", "-vf",
                    "geq=lum='if(between(T,8,14),60,mod(X*3+Y+T*400,255))':cb=128:cr=128", "-t", "20", str(video)], check=True)
    (tmp_path / "project.json").write_text(json.dumps({"video_path": str(video)}))
    (tmp_path / "barra.json").write_text("{}")
    return tmp_path


def test_personagem_parado_sai_sozinho_menos_quando_alguem_fala(saving):
    video = saving / "live.mp4"
    (low, high, kind), = rules.measure(saving, video, [(0.0, 20.0)], set())[0]
    assert kind == "parado" and abs(low - 8) < 0.8 and abs(high - 14) < 0.8
    assert rules.measure(saving, video, [(0.0, 20.0)], set(), speech=[9.0])[0] == []
    assert rules.measure(saving, video, [(7.0, 15.0)], set())[0] == []  # vídeo quase todo parado é assim mesmo


def test_diretor_tira_cena_fraca_corta_parte_morta_e_chama_reserva(saving, monkeypatch):
    from highlights import pipeline
    from highlights.ai import director
    item = lambda a, b: PlanItem("a", a, b, True, f"cena {a}", 1.0, "luta")
    monkeypatch.setattr(pipeline, "build_review_plan", lambda *a, **k: ReviewPlan(
        [replace(item(0, 3), id="b"), item(3, 8), item(16, 20)], [], "", "t", "", reserves=[item(14.0, 17.5)]))
    monkeypatch.setattr(pipeline, "log_run", lambda *a, **k: None)
    monkeypatch.setenv("PAJAU_FISCAL", "false")
    grade = lambda n, *dead: {"nota": n, "mortas": list(dead), "o_que": "andando"}
    monkeypatch.setattr(director, "watch", lambda *a: ({0: grade(0), 1: grade(3, (3.0, 4.6)), 2: grade(2)}, "uso"))
    plan = pipeline.plan_with_ai(saving, [Candidate("a", 0.0, 20.0, 1.0, [])], "luta", "", 14, "16:9")
    assert [(i.start, i.end) for i in plan.items] == [(4.6, 8), (14.42, 20)]  # reserva sem nota não entra sozinha
    assert "1 cena" in plan.montage[0] and any("andando" in r["tipo"] for r in plan.removed)
    monkeypatch.setattr(director, "watch", lambda *a: ({i: grade(0) for i in range(4)}, "uso"))
    plan = pipeline.plan_with_ai(saving, [Candidate("a", 0.0, 20.0, 1.0, [])], "luta", "", 14, "16:9")
    assert not plan.items and "não vale a pena gerar" in plan.summary


def test_reserva_boa_entra_no_lugar_da_fraca():
    from highlights.montage import polish
    scene = lambda a, b: {"id": "a", "start": a, "end": b, "transition": "zoom"}
    grade = lambda n: {"nota": n, "mortas": [], "o_que": "x"}
    clean, spare, removed, _ = polish([scene(0, 20), scene(30, 50), scene(90, 110)], [scene(60, 80), scene(120, 125)],
                                      {0: grade(2), 1: grade(1), 2: grade(3), 3: grade(3), 4: grade(1)}, 60, rules.enforce)
    assert [i["start"] for i in clean] == [0, 60, 90] and not spare and len(removed) == 1


def test_todo_trecho_com_linha_do_tempo_vai_com_fotos(tmp_path):
    from PIL import Image
    from highlights.ai.plan import ImagePart, _request_parts
    photo = tmp_path / "zoom" / "f.jpg"
    photo.parent.mkdir()
    Image.new("RGB", (64, 36)).save(photo)
    many = [Candidate(f"s{i}", i * 10.0, i * 10.0 + 9, 1.0, [str(photo)], frame_times=[i * 10.0]) for i in range(35)]
    assert sum(isinstance(p, ImagePart) for p in _request_parts(many, "x", "", 60, 25)) == 35


def test_sobra_de_cena_sai_e_reserva_nao_parte_a_luta():
    from highlights.montage import insert, polish
    scene = lambda a, b, why: {"id": "a", "start": a, "end": b, "transition": "corte", "reason": why}
    grade = lambda n: {"nota": n, "mortas": [], "o_que": "x"}
    clean = [scene(0, 20, "boss"), scene(30, 50, "luta"), scene(52, 56, "luta"), scene(90, 96, "duelo"), scene(98, 115, "duelo")]
    kept, _, removed, _ = polish(clean, [], {0: grade(3), 1: grade(0), 2: grade(2), 3: grade(3), 4: grade(3)}, 60, rules.enforce)
    assert [i["start"] for i in kept] == [0, 90, 98] and "sobra" in removed[-1]["tipo"]
    assert [i["start"] for i in insert(kept, scene(200, 210, "fim"))] == [0, 200, 90, 98]
    assert [i["start"] for i in insert([scene(50, 60, "x")], scene(10, 20, "y"))] == [10, 50]


def test_escuro_curto_do_golpe_especial_fica_e_carregamento_sai():
    from highlights.analysis.rules import forbidden
    issen = {"tipo": "tela preta", "em": 1409.5, "ate": 1410.1}
    loading = {"tipo": "tela preta", "em": 2360.0, "ate": 2361.6}
    assert [kind for *_, kind in forbidden([issen, loading], set())] == ["tela preta"]
    assert forbidden([issen], set()) == []
