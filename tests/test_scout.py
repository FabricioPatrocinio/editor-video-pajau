import json
from pathlib import Path

from highlights import pipeline
from highlights.ai import scout, who
from tests.test_live_index import _setup


def note(start, end, **more):
    return {"start": start, "end": end, "quedas": [], "finalizacoes": [], "dominio": [], "apanhou": [], "morreu": 0,
            "boss": False, "o_que": "", **more}


def test_olheiro_ve_lutas_comuns_e_som_alto_sem_dono_mas_nao_boss():
    segments = [{"start": 100, "end": 160, "descricao": "Luta com inimigos comuns", "cena": ""},
                {"start": 200, "end": 300, "descricao": "Boss Benkei, 1ª tentativa, vários golpes", "cena": ""},
                {"start": 400, "end": 450, "descricao": "Menu", "cena": ""},
                {"start": 500, "end": 560, "descricao": "pátio", "luta": "comum"},
                {"start": 600, "end": 660, "descricao": "luta", "luta": "boss"}]
    spans = scout.fights(segments, [(210.0, 220.0), (700.0, 710.0)], 705.0)
    assert spans == [(94, 166), (494, 566), (694, 705)]


def test_luta_longa_vai_em_pedacos_de_um_minuto():
    groups = scout._batches([(0, 420), (500, 1000)])
    assert all(b - a <= 1.5 * scout.PIECE for g in groups for a, b in g)
    assert [sum(b - a for a, b in g) <= scout.BATCH for g in groups] == [True, True]


def test_nota_do_pc_sequencia_perfeita_ganha_de_minutos_mornos():
    found = scout.sequences([
        note(0, 60, quedas=[10, 14, 20], finalizacoes=[20]),
        note(100, 220, dominio=[{"de": 100, "ate": 215, "nota": "B", "maxima": False}], quedas=[110]),
        note(300, 360, quedas=[320], apanhou=[319, 320, 321]),
        note(400, 460, quedas=[410, 430, 450], morreu=440),
        note(500, 560, quedas=[510, 511, 512], boss=True)])
    assert [(g["start"], g["forca"]) for g in found][:2] == [(6, 3), (99, 2)]
    assert found[2]["pontos"] < 0 and found[2]["forca"] == 1
    assert [g["quedas"] for g in found] == [3, 1, 1, 1, 1]  # depois da morte não conta, e boss fica de fora


def test_trecho_escolhido_contem_a_sequencia_inteira():
    best = {"start": 90.0, "end": 130.0, "forca": 3}
    segments = [{"start": 100, "end": 125, "usar": True, "forca": 1}, {"start": 126, "end": 140, "usar": True, "forca": 2},
                {"start": 95, "end": 130, "usar": True, "forca": 1, "luta": "boss", "short": 2}]
    kept = scout.strengthen(segments, [best])
    assert (kept[0]["start"], kept[0]["end"], kept[0]["forca"]) == (90, 140, 3)
    assert kept[1]["start"] == 95 and len(kept) == 2


def test_anotacao_torta_da_ia_nao_derruba():
    raw = [{"luta": 9}, {"luta": 1, "quedas": [5, 500], "dominio": [{"de": 0, "ate": 99, "nota": None}], "morreu": 900}]
    assert scout._clean(raw, [(0, 60)]) == [note(0, 60, quedas=[5.0], dominio=[
        {"de": 0, "ate": 60, "nota": "", "maxima": False}])]


def test_olheiro_passa_uma_vez_e_chega_na_escolha_e_na_montagem(tmp_path, monkeypatch):
    index = {"resumo": "", "segmentos": [{"start": 100, "end": 200, "descricao": "Luta", "usar": False, "forca": 1, "cena": ""}]}
    video, output = _setup(tmp_path, monkeypatch, index)
    monkeypatch.setenv("PAJAU_OLHEIRO", "1")
    monkeypatch.setattr(pipeline, "_sound", lambda *a: 1 / 0)
    calls = []
    monkeypatch.setattr(scout, "watch", lambda *a: calls.append(1) or (
        [note(94, 206, quedas=[120, 125, 130], finalizacoes=[130])], "uso"))
    seen = []
    monkeypatch.setattr("highlights.ai.plan.build_map_from_index", lambda idx, b, a, t, found: (seen.append(found) or (
        {"resumo": "", "segmentos": [{"start": 118, "end": 128, "descricao": "Luta", "usar": True, "forca": 1}]}, "uso")))
    for _ in range(2):
        _, candidates, _ = pipeline.find_segments_with_map(str(video), "mortes em sequência", "", 60)
    assert calls == [1] and seen[0][0]["forca"] == 3 and "3 inimigos derrotados" in seen[0][0]["o_que"]
    assert candidates[0].start <= 116 and candidates[0].end >= 132 and "OLHEIRO, força 3" in candidates[0].description


def test_olheiro_que_falha_nao_para_a_analise(tmp_path, monkeypatch):
    index = {"resumo": "", "segmentos": [{"start": 100, "end": 200, "descricao": "Luta", "usar": True, "forca": 3}]}
    video, output = _setup(tmp_path, monkeypatch, index)
    monkeypatch.setenv("PAJAU_OLHEIRO", "1")
    monkeypatch.setattr(pipeline, "_sound", lambda *a: 1 / 0)
    monkeypatch.setattr(scout, "watch", lambda *a: 1 / 0)
    monkeypatch.setattr("highlights.ai.plan.build_map_from_index", lambda idx, b, a, t, found: (idx, "uso"))
    _, candidates, _ = pipeline.find_segments_with_map(str(video), "luta", "", 60)
    assert len(candidates) == 1 and not (output / "olheiro.json").exists()  # tenta de novo na próxima


def _identify(tmp_path, monkeypatch, answer, name="live", game="Onimusha: Way of the Sword"):
    monkeypatch.setenv("PAJAU_QUEM", "1")
    monkeypatch.setattr(who, "grab_frame", lambda video, t, path, width: path)
    monkeypatch.setattr(who, "_ask", lambda photos, folder, game: {**{k: "" for k in who._TEXTS}, "tem_luta": True, "foto": 99,
                                                                   **answer})
    return who.identify("v.mp4", tmp_path / name, 100, game)


def test_quem_e_quem_pergunta_so_na_primeira_vez_do_personagem(tmp_path, monkeypatch):
    first = _identify(tmp_path, monkeypatch, {"personagem": "Musashi", "vida": "errado"})
    assert not first.get("confirmado") and first["foto"] == who.PHOTOS
    who.confirm(tmp_path / "live", {**first, "vida": "canto inferior esquerdo"})
    again = _identify(tmp_path, monkeypatch, {"personagem": "musashi", "vida": "outra"}, "outra", "onimusha way of the sword")
    assert again["confirmado"] and again["vida"] == "canto inferior esquerdo"
    assert not _identify(tmp_path, monkeypatch, {"personagem": "Sasaki"}, "terceira").get("confirmado")
    assert "Musashi" in who.prompt_text(again) and "canto inferior esquerdo" in who.prompt_text(again)


def test_quem_e_quem_refaz_quando_a_pessoa_diz_o_jogo(tmp_path, monkeypatch):
    _identify(tmp_path, monkeypatch, {"personagem": "samurai"}, game="")
    assert _identify(tmp_path, monkeypatch, {"personagem": "Musashi"})["personagem"] == "Musashi"


def test_sem_quem_e_quem_tudo_segue(tmp_path, monkeypatch):
    monkeypatch.setenv("PAJAU_QUEM", "1")
    monkeypatch.setattr(who, "grab_frame", lambda *a: 1 / 0)
    assert who.identify("v.mp4", tmp_path / "x", 100) == {} and who.prompt_text({}) == ""


def test_sem_apanhar_tambem_e_feito_que_precisa_de_prova():
    from highlights.honesty import claims
    assert claims("Vergil SSS sem apanhar") and not claims("Vergil SSS sem apanhar", {"sem tomar dano"})


def test_tela_confirma_quem_e_quem_antes_de_gastar(tmp_path, monkeypatch):
    import time

    from fastapi.testclient import TestClient

    from highlights.ai import intent
    from highlights.web import app as web
    from highlights.web import jobs
    from tests.test_intent import sheet
    monkeypatch.chdir(tmp_path)
    video = tmp_path / "live.mp4"
    video.write_bytes(b"x")
    monkeypatch.setattr("highlights.ai.config.check_ai_ready", lambda *a: "")
    monkeypatch.setattr(web, "save_settings", lambda s: s)
    monkeypatch.setattr(web, "_is_vertical", lambda source: False)
    monkeypatch.setattr(intent, "read_request", lambda *a: (sheet(), ""))
    monkeypatch.setattr("highlights.download.youtube.probe_video", lambda path: {"duration": 4000})
    monkeypatch.setattr(who, "grab_frame", lambda v, t, path, width: path.write_bytes(b"jpg") and path)
    monkeypatch.setattr(who, "_ask", lambda *a: {"jogo": "", "personagem": "samurai", "aparencia": "manto cinza", "vida": "",
                                                 "inimigos": "", "finalizacao": "", "nota": "", "tem_luta": True, "foto": 3})
    monkeypatch.setenv("PAJAU_QUEM", "1")
    started = []
    monkeypatch.setattr(web, "_start_analysis", lambda draft: started.append(draft) or "/progresso/x")
    client = TestClient(web.app)

    def ask():
        answer = client.post("/analisar", data={"caminho": str(video), "formato": "16:9", "duracao": "10", "pedido": "lutas"},
                             follow_redirects=False)
        job = jobs.JOBS[answer.headers["location"].rsplit("/", 1)[1]]
        while not (job.done or job.error):
            time.sleep(0.02)
        assert not job.error, job.error
        return job.result_url

    url = ask()
    page = client.get(url).text
    assert url.startswith("/entendi/") and not started and "Quem é quem" in page and "manto cinza" in page
    assert client.get(url.replace("entendi", "quem") + ".jpg").content == b"jpg"
    client.post(url.replace("entendi", "comecar"), follow_redirects=False, data={
        "formato": "16:9", "duracao": "10", "quem_jogo": "Onimusha", "quem_personagem": "Musashi", "quem_aparencia": "manto"})
    assert started[0]["game"] == "Onimusha" and who.known("onimusha")[0]["personagem"] == "Musashi"
    assert ask() == "/progresso/x"  # já confirmado: não pergunta mais
