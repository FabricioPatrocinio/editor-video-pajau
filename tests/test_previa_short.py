"""#49: o Short de luta abre com a prévia do golpe mais forte, cortada logo antes do impacto."""
from highlights import learn, montage
from highlights.export.transitions import lively


def luta(start, end, **extra):
    return {"id": "c1", "start": start, "end": end, "kind": "luta", "chapter": "Boss", "transition": "corte", **extra}


def test_abre_com_o_golpe_mais_forte():
    clean = [luta(100, 130)]
    hits = [{"em": 110.0, "forca": 2}, {"em": 127.0, "forca": 3}, {"em": 125.0, "forca": 3}]
    out, note = montage.preview(clean, hits, [])
    assert out[0]["kind"] == "amostra" and out[0]["end"] == 126.85 and out[0]["start"] == 124.35  # o 3 mais tarde
    assert out[1]["start"] == 100 and out[1]["transition"] == "corte" and "prévia" in note
    assert [i["transition"] for i in lively(out)] == ["corte", "corte"]  # depois da prévia, corte seco


def test_sem_previa_quando_nao_precisa():
    assert montage.preview([luta(100, 130)], [{"em": 102.0, "forca": 3}], [])[1] == ""  # o golpe já está no começo
    assert montage.preview([luta(100, 130)], [{"em": 120.0, "forca": 1}], [])[1] == ""  # golpe comum
    assert montage.preview([luta(100, 130)], [], [])[1] == ""  # sem golpes (conversa, corrida)
    assert montage.preview([luta(100, 130)], [{"em": 120.0, "forca": 3}], [(118, 119, "morte")])[1] == ""  # proibido
    teaser = [luta(120, 123, kind="amostra"), luta(100, 130)]
    assert montage.preview(teaser, [{"em": 125.0, "forca": 3}], [])[0] == teaser  # já tem amostra


def test_aprendizado_compara_com_e_sem_previa():
    video = lambda previa, aos25: {"short": True, "id": str(aos25), "analise": {
        "pronto": True, "trechos": [], "revistos": [], "aos_25": aos25, "previa": previa}}
    videos = [video(True, 0.7), video(True, 0.65), video(True, 0.6), video(False, 0.54), video(False, 0.5), video(False, 0.55)]
    text = " ".join(l["texto"] for l in learn.lessons(videos))
    assert "com a prévia do golpe no começo ficam 65%" in text and "sem ela, 54%" in text


def test_gancho_entra_depois_da_previa(tmp_path):
    import subprocess
    from highlights.export.ffmpeg import export_cuts
    from highlights.models import Cut
    video = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30", "-t", "8",
                    str(video)], check=True)
    looks = [{"kind": "amostra"}, {"kind": "luta"}]
    export_cuts(video, [Cut(start=5.0, end=7.0, score=1), Cut(start=0.0, end=4.0, score=1)], tmp_path / "out", "9:16",
                looks=looks, shorts={"follow": False, "punch": False, "subtitles": False}, hook="TENTATIVA 21")
    assert not (tmp_path / "out" / "clip_01.ass").exists()
    assert "TENTATIVA" in (tmp_path / "out" / "clip_02.ass").read_text(encoding="utf-8")


def test_corte_nao_cai_no_meio_da_fala():
    """#47: frases da transcrição (segundos da live). O corte inclui a frase ou sai dela, até 1,5 s."""
    spans = [(98.0, 101.0), (119.0, 125.0), (140.0, 150.0)]
    out = montage.whole_speech([luta(99.0, 120.0)], spans, [])[0]
    assert (out["start"], out["end"]) == (97.85, 118.9)  # começo pega a frase toda; o fim sai da frase longa
    out = montage.whole_speech([luta(100.0, 124.0)], spans, [])[0]
    assert (out["start"], out["end"]) == (101.05, 125.2)  # a frase do começo já ia longe: começa depois dela
    assert montage.whole_speech([luta(100.0, 145.0)], spans, [])[0]["end"] == 145.0  # no meio de uma frase longa: fica
    assert montage.whole_speech([luta(98.8, 130.0)], spans, [(97.5, 98.9, "morte")])[0]["start"] == 98.8  # proibido antes
    assert montage.whole_speech([luta(99.6, 130.0)], spans, [(97.5, 98.9, "morte")])[0]["start"] == 101.05  # sai da frase
    teaser = luta(99.0, 101.5, kind="amostra")
    assert montage.whole_speech([teaser], spans, [])[0] == teaser
