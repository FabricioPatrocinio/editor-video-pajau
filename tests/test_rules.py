import json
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
    assert health.events(series(.9, .9, 0, 0, 0, 0, 0, 0, 0, 0, .9, .9)) == {"golpes": [], "mortes": []}
    assert health.events(series(1, 1, 1, .9, .8, .7, .7, .7))["golpes"] == [0.75]
    assert health.events(series(.4, .4, .2, .2, 0, 0, 0))["mortes"] == [1.0]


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
    plan = pipeline.plan_with_ai(live, [Candidate("a", 0.0, 20.0, 1.0, [])], "lutas sem tomar dano", "", 45, "9:16")
    assert {e["motivo"] for e in seen} == {"golpe sofrido", "tela preta"}  # a IA foi avisada antes
    for item in plan.items:
        assert item.end <= 8.0 or item.start >= 8.0            # nada atravessa o golpe
        assert item.end <= 14.0 or item.start >= 15.0          # nem a tela preta
    assert {r["tipo"] for r in plan.removed} == {"golpe sofrido", "tela preta"}


def test_sem_proibicao_de_dano_so_tira_tela_preta(live):
    ranges, notes = rules.measure(live, live / "live.mp4", [(0.0, 20.0)], set())
    assert [kind for *_, kind in ranges] == ["tela preta"] and not notes
