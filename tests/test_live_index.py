import json
from pathlib import Path

from highlights import pipeline


def _setup(tmp_path, monkeypatch, index):
    monkeypatch.chdir(tmp_path)
    video = tmp_path / "live.mp4"
    video.write_bytes(b"x")
    monkeypatch.setattr("highlights.download.youtube.probe_video", lambda path: {"duration": 600.0})
    monkeypatch.setattr(pipeline, "_fingerprint", lambda path: "abc123abc123")
    monkeypatch.setattr(pipeline, "transcription_enabled", lambda: False)
    monkeypatch.setattr(pipeline, "_map_frames", lambda *a, **k: [])
    monkeypatch.setattr("highlights.analysis.frames.sample_frames", lambda *a, **k: [])
    output = Path("output") / "live-abc123abc1"
    output.mkdir(parents=True)
    (output / "mudo.json").write_text("[]")
    if index:
        (output / "mapa.json").write_text(json.dumps(index))
    return video, output


def test_live_mapeada_usa_o_indice_sem_olhar_fotos(tmp_path, monkeypatch):
    index = {"resumo": "Dois bosses.", "segmentos": [{"start": 100, "end": 200, "descricao": "boss 1", "usar": True, "forca": 3},
                                                       {"start": 300, "end": 400, "descricao": "boss 2", "usar": False}]}
    video, output = _setup(tmp_path, monkeypatch, index)
    calls = []
    monkeypatch.setattr("highlights.ai.plan.build_map_from_index", lambda idx, *a: (calls.append("indice") or (
        {"resumo": "ok", "segmentos": [{"start": 300, "end": 400, "descricao": "boss 2", "usar": True}]}, "uso")))
    monkeypatch.setattr("highlights.ai.plan.build_live_map", lambda *a: calls.append("fotos"))
    _, candidates, _ = pipeline.find_segments_with_map(str(video), "o outro boss", "", 60)
    assert calls == ["indice"] and candidates[0].start == 296  # a folga é o intervalo entre as fotos
    assert json.loads((output / "mapa.json").read_text()) == index  # o índice completo não é trocado


def test_indice_sem_o_pedido_olha_a_live_de_novo(tmp_path, monkeypatch):
    video, output = _setup(tmp_path, monkeypatch, {"resumo": "", "segmentos": [{"start": 1, "end": 2, "usar": False, "forca": 1}]})
    calls = []
    monkeypatch.setattr("highlights.ai.plan.build_map_from_index",
                        lambda *a: (calls.append("indice") or ({"resumo": "", "segmentos": []}, "uso")))
    monkeypatch.setattr("highlights.ai.plan.build_live_map", lambda *a: (calls.append("fotos") or (
        {"resumo": "novo", "segmentos": [{"start": 50, "end": 90, "descricao": "papo", "usar": True}]}, "uso")))
    _, candidates, _ = pipeline.find_segments_with_map(str(video), "papo com o chat", "", 60)
    assert calls == ["indice", "fotos"] and len(candidates) == 1


def test_mapa_antigo_feito_com_poucas_fotos_e_refeito(tmp_path, monkeypatch):
    video, _ = _setup(tmp_path, monkeypatch, {"resumo": "", "segmentos": [{"start": 1, "end": 99, "usar": True}]})
    calls = []
    monkeypatch.setattr("highlights.ai.plan.build_live_map", lambda *a: (calls.append("fotos") or (
        {"resumo": "novo", "segmentos": [{"start": 50, "end": 90, "usar": True, "forca": 3}]}, "uso")))
    pipeline.find_segments_with_map(str(video), "luta", "", 60)
    assert calls == ["fotos"]


def test_trechos_demais_ficam_so_os_mais_fortes():
    part = lambda start, force: {"start": start, "end": start + 200, "usar": True, "forca": force}
    kept = pipeline._strongest([part(0, 1), part(300, 3), part(600, 2), part(900, 2), part(1200, 1)], 60)
    assert [s["start"] for s in kept] == [300, 600, 900]


def test_luta_do_boss_traz_o_encontro_e_a_vitoria(tmp_path, monkeypatch):
    index = {"resumo": "", "segmentos": [
        {"start": 3075, "end": 3190, "descricao": "encontro com Sasaki", "usar": False, "forca": 2, "cena": "encontro"},
        {"start": 3329, "end": 3599, "descricao": "luta com Sasaki", "usar": True, "forca": 3},
        {"start": 3599, "end": 3748, "descricao": "vitória sobre Sasaki", "usar": False, "forca": 2, "cena": "vitoria"},
        {"start": 100, "end": 160, "descricao": "encontro de outro boss", "usar": False, "forca": 2, "cena": "encontro"}]}
    video, _ = _setup(tmp_path, monkeypatch, index)
    monkeypatch.setattr("highlights.download.youtube.probe_video", lambda path: {"duration": 4000.0})
    monkeypatch.setattr("highlights.ai.plan.build_map_from_index", lambda idx, *a: (idx, "uso"))
    _, candidates, _ = pipeline.find_segments_with_map(str(video), "boss", "", 600)
    texts = [c.description for c in candidates]
    assert len(candidates) == 3 and texts[0].startswith("[CENA DO JOGO: encontro") and "vitória" in texts[2]
    _, candidates, _ = pipeline.find_segments_with_map(str(video), "boss", "sem cutscene", 600)
    assert [c.description for c in candidates] == ["luta com Sasaki"]  # o pedido proibiu: não entra
    _, candidates, _ = pipeline.find_segments_with_map(str(video), "boss", "", 45, each=45)
    assert len(candidates) == 1  # Short: a IA decide, sem forçar a história
