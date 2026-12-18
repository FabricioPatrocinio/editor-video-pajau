"""Idioma da publicação (#55): português sai igual a antes, inglês sai todo em inglês, e os dois levam a tradução."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from highlights import channel, language, montage, pipeline, youtube
from highlights.ai import covers_ai, translate, tutorial
from highlights.ai.plan import Candidate, PlanItem, ReviewPlan
from highlights.ai.prompt import SYSTEM_PROMPT
from highlights.ai.usage import Usage
from highlights.honesty import claims, kinds, trim
from highlights.web import app as web
from highlights.web import logic
from tests.test_rules import live  # noqa: F401
from tests.test_youtube import connect, fake, finish, ready  # noqa: F401

SITE = {"origin": "http://testserver"}


def test_portugues_nao_muda_nada_e_ingles_nao_manda_escrever_em_portugues():
    for text in (SYSTEM_PROMPT, covers_ai.COVER_PROMPT, tutorial.PROMPT):
        assert "em português do Brasil" in text  # se a frase mudar, a troca deixa de funcionar
        assert language.prompt(text, "pt") == language.prompt(text, "pt+en") == text
        for choice in ("en", "en+pt"):
            assert "português do Brasil" not in language.prompt(text, choice)
    assert language.main("xx") == "pt" and language.second("en+pt") == "pt" and language.second("en") == ""


def test_canal_guarda_o_idioma_e_editar_nao_perde():
    saved = channel.save_channel("Meu canal", "bosses")
    assert saved["idioma"] == "pt" and "português do Brasil" in channel.channel_prompt({**saved, "shorts": [{"titulo": "a", "views": 1}]}, "9:16")
    client = TestClient(web.app)
    assert 'id="canal-idioma"' in client.post("/canais/idioma", data={"canal": saved["id"], "idioma": "en+pt"}).text
    assert client.post("/canais/idioma", data={"canal": saved["id"], "idioma": "xx"}).status_code == 400
    again = channel.save_channel("Meu canal", "outra coisa", saved["id"])
    assert again["idioma"] == "en+pt"
    assert "Escreva em inglês" in channel.channel_prompt({**again, "shorts": [{"titulo": "a", "views": 1}]}, "9:16")


@pytest.mark.parametrize("text", [
    "Flawless Benkei", "Untouched by Dohatsu", "Beat him on my first attempt", "First-try Benkei", "Without taking damage",
    "Without getting hit", "I never got hit", "I didn’t die", "Undefeated", "Damage-free run", "no damage", "no hit"])
def test_feito_em_ingles_tambem_e_barrado(text):
    assert claims(text)


@pytest.mark.parametrize("text", ["One hit to finish Benkei", "The final blow on Benkei", "He hits hard", "My first time in Kyoto",
                                  "Massive damage", "Trying again"])
def test_frase_honesta_em_ingles_passa(text):
    assert not kinds(text)


def test_tira_o_feito_em_ingles_sem_deixar_frase_pela_metade():
    assert trim("Beat Benkei in Onimusha on my first try") == "Beat Benkei in Onimusha"
    assert trim("Onimusha: Dohatsu duel (Flawless)") == "Onimusha: Dohatsu duel"


def test_textos_fixos_do_video_longo_em_ingles():
    items = [{"start": n * 20, "end": n * 20 + 20, "kind": "boss_vitoria", "chapter": c} for n, c in enumerate(["Bridge", "", "Benkei"])]
    pub = pipeline.quality_tag({"titles": ["Benkei falls"], "description": "A duel.", "idioma": "en"}, "1440p 60FPS")
    text = pipeline.publication_text(pub, items, "16:9")
    assert "Gameplay in 1440p" in text and "boss_vitoria" not in text and "0:20 Gameplay" in text
    assert "Gameplay em 1440p" in pipeline.quality_tag({"titles": ["a"], "description": "b"}, "1440p 60FPS")["description"]


class Provider:
    def __init__(self, result):
        self.result = result

    def generate_plan(self, prompt, parts, schema=None, hint=""):
        self.prompt = prompt
        return self.result, Usage(1, 1)


def test_traducao_confere_os_feitos_e_a_quantidade(monkeypatch):
    provider = Provider({"titles": ["Benkei falls at last", "Flawless!"], "description": "I beat him untouched.", "chapters": ["The bridge"]})
    monkeypatch.setattr(translate, "get_provider", lambda settings: provider)
    result, _ = translate.translate({"titles": ["Benkei caiu", "Benkei perfeito"], "description": "Venci."}, ["A ponte", "A ponte", ""], "en")
    assert "para inglês" in provider.prompt
    assert result == {"idioma": "en", "titles": ["Benkei falls at last", ""], "description": "", "capitulos": {"A ponte": "The bridge"}}
    provider.result = {"titles": ["só um"], "description": "ok", "chapters": []}
    result, _ = translate.translate({"titles": ["a", "b"], "description": "c"}, ["x"], "en")
    assert result["titles"] == [] and result["capitulos"] == {} and result["description"] == "ok"


def test_traducao_que_falha_so_avisa(tmp_path, monkeypatch):
    def broken(*_):
        raise RuntimeError("sem internet")
    monkeypatch.setattr(translate, "translate", broken)
    item = PlanItem(id="a", start=0, end=9, accepted=True, reason="r", confidence=1, kind="luta")
    plan = ReviewPlan([item], [], "", "", "")
    plan.publication, plan.warnings = {"titles": ["Oi"], "idioma": "pt+en"}, []
    pipeline._translate(tmp_path, plan)
    assert "traducao" not in plan.publication and "inglês" in plan.warnings[0]
    plan.publication, plan.warnings = {"titles": ["Oi"]}, []
    pipeline._translate(tmp_path, plan)  # um idioma só: nem chama
    assert not plan.warnings


def test_o_que_vai_para_o_youtube():
    assert "defaultLanguage" not in youtube.video_metadata("T", "D", "publico")["snippet"]
    assert set(youtube.video_metadata("T", "D", "publico")) == {"snippet", "status"}
    only = youtube.video_metadata("T", "D", "publico", choice="en")
    assert only["snippet"]["defaultLanguage"] == "en" and "localizations" not in only
    both = youtube.video_metadata("T", "D", "publico", vertical=True, choice="pt+en",
                                  translation={"idioma": "en", "titulo": "The <T>", "descricao": "Desc"})
    assert both["snippet"]["defaultLanguage"] == "pt-BR"
    assert both["localizations"] == {"en": {"title": "The ‹T›", "description": "Desc\n\n#Shorts"}}
    assert "localizations" not in youtube.video_metadata("T", "D", "publico", choice="pt+en", translation={"idioma": "en", "titulo": " "})


def test_envio_pede_a_parte_das_traducoes(tmp_path):
    connect()
    video, asked = tmp_path / "v.mp4", []
    video.write_bytes(b"x")

    def api(request):
        if request.method == "POST":
            asked.append(request.url.params["part"])
            return httpx.Response(200, headers={"location": "https://up/1"})
        return httpx.Response(200, json={"id": "v1"})
    youtube.upload(video, youtube.video_metadata("T", "D", "publico"), "", client=fake(api))
    youtube.upload(video, youtube.video_metadata("T", "D", "publico", choice="pt+en", translation={"idioma": "en", "titulo": "E"}), "", client=fake(api))
    assert asked == ["snippet,status", "snippet,status,localizations"]


def test_os_dois_titulos_na_tela_pronto(ready):  # noqa: F811
    folder, calls = ready
    connect()
    plan = json.loads((folder / "ia-plan.json").read_text())
    plan["publication"].update(idioma="pt+en", traducao={"idioma": "en", "titles": ["Title A", "Title B"], "description": "English.", "capitulos": {}})
    (folder / "ia-plan.json").write_text(json.dumps(plan))
    client = TestClient(web.app)
    text = client.get("/pronto/live").text
    assert "Em inglês" in text and 'value="Title A"' in text and 'data-other="Title B"' in text
    web._publish(folder, lambda *_: None)  # sozinho: o 1º título e a tradução dele
    assert calls[-1]["localizations"]["en"]["title"] == "Title A" and "#x" in calls[-1]["localizations"]["en"]["description"]
    web._publish(folder, lambda *_: None, title="Título B")
    assert calls[-1]["localizations"]["en"]["title"] == "Title B"
    web._publish(folder, lambda *_: None, title="Mudei à mão")
    assert "localizations" not in calls[-1]
    answer = client.post("/youtube/publicar/live", headers=SITE, follow_redirects=False, data={
        "titulo": "Meu", "descricao": "D", "visibilidade": "privado", "titulo2": "Mine", "descricao2": "E"})
    finish(client, answer)
    assert calls[-1]["localizations"]["en"] == {"title": "Mine", "description": "E"}
    assert 'value="Mine"' in client.get("/pronto/live").text


def test_corte_acha_as_frases_da_live_e_o_idioma_segue_ate_os_textos(live, monkeypatch):  # noqa: F811
    """falas.json fica na pasta da live; o corte procurava na dele e a fala saía pela metade (#47)."""
    cut = live / "cortes" / "01"
    cut.mkdir(parents=True)
    (cut / "project.json").write_text((live / "project.json").read_text())
    (live / "falas.json").write_text("[[1.0, 2.5]]")
    spoken, asked = [], []
    monkeypatch.setattr(pipeline, "build_review_plan", lambda *a, **k: asked.append(k["choice"]) or ReviewPlan(
        [PlanItem("a", 0.0, 7.0, True, "luta", 1.0, "luta")], [], "", "t", "", publication={"titles": ["Flawless!"]}))
    monkeypatch.setattr(pipeline, "log_run", lambda *a, **k: None)
    monkeypatch.setenv("PAJAU_FISCAL", "false")
    real = montage.whole_speech
    monkeypatch.setattr(montage, "whole_speech", lambda clean, spans, ranges: spoken.extend(spans) or real(clean, spans, ranges))
    plan = pipeline.plan_with_ai(cut, [Candidate("a", 0.0, 20.0, 1.0, [])], "luta", "", 8, "9:16", choice="en")
    assert spoken == [(1.0, 2.5)] and asked == ["en"]
    assert plan.publication["idioma"] == "en" and plan.publication["titles"] == ["Best moments"]
