import json
import subprocess
from pathlib import Path

from PIL import Image

from highlights.export.covers import _scene_time, make_covers, retext_cover
from highlights.pipeline import publication_text

ITEMS = [{"start": 1.0, "end": 3.0, "chapter": "Boss 1", "reason": "vitória"},
         {"start": 4.0, "end": 5.0, "chapter": "Boss 2", "reason": "reação"}]


def test_segundo_fora_do_video_cai_no_meio_do_primeiro_trecho():
    assert _scene_time(2.5, ITEMS) == 2.5
    assert _scene_time(99, ITEMS) == 2.0
    assert _scene_time("lixo", ITEMS) == 2.0


def test_gera_capas_e_troca_o_texto(tmp_path):
    video = tmp_path / "live.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=10",
                    "-t", "6", str(video)], check=True)
    ideas = [{"time": 2, "text": "Ele não acreditou", "why": "reação"}]
    covers = make_covers(video, ideas, ITEMS, tmp_path / "capas", "16:9")
    assert len(covers) == 1 and Image.open(covers[0]["path"]).size == (1920, 1080)

    # Sem ideias da IA: usa os trechos com o nome do capítulo.
    fallback = make_covers(video, [], ITEMS, tmp_path / "capas2", "9:16")
    assert [c["text"] for c in fallback] == ["Boss 1", "Boss 2"]
    assert Image.open(fallback[0]["path"]).size == (1080, 1920)

    retext_cover(tmp_path / "capas", 1, "Novo texto")
    assert json.loads((tmp_path / "capas" / "capas.json").read_text())["covers"][0]["text"] == "Novo texto"


def test_ideias_de_capa_vao_no_fim_do_texto():
    pub = {"titles": ["A"], "description": "D", "hashtags": ["#x"],
           "covers": [{"time": 1, "text": "UAU", "why": "porque sim"}]}
    text = publication_text(pub, ITEMS, "9:16")
    assert text.endswith("1. UAU — porque sim") and text.index("#x") < text.index("Ideias de capa")


def test_cenas_candidatas_revezam_entre_trechos(tmp_path):
    from highlights.export.covers import scene_candidates
    video = tmp_path / "live.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=10",
                    "-t", "40", str(video)], check=True)
    items = [{"start": 0.0, "end": 15.0}, {"start": 20.0, "end": 35.0}]
    scenes = scene_candidates(video, items, tmp_path / "cenas", count=4)
    assert 1 <= len(scenes) <= 4
    assert any(s["time"] < 15 for s in scenes) and any(s["time"] >= 20 for s in scenes)



def test_so_a_palavra_que_pesa_ganha_a_cor():
    from highlights.ai.covers_ai import mark
    from highlights.export.covers import _marked, readable
    assert mark("Benkei caiu de vez", "CAIU") == "Benkei *caiu* de vez"
    assert mark("21 tentativas depois", "21 tentativas") == "*21 tentativas* depois"
    assert mark("Benkei caiu", "nada") == "Benkei caiu"
    from highlights.export.covers import _lines

    def colored(text):
        lines = [line.split() for line in _lines(text.replace("*", ""))]
        return [lines[n][i] for n, found in _marked(text).items() for i in sorted(found)]
    assert colored("Benkei *caiu* de vez") == ["CAIU"]
    assert colored("*21 tentativas* depois") == ["21", "TENTATIVAS"]
    assert _marked("sem destaque") == {}
    fire, night = Image.new("RGB", (100, 50), (230, 40, 20)), Image.new("RGB", (100, 50), (10, 10, 20))
    assert readable("vermelho", night) == "vermelho" and readable("vermelho", fire) != "vermelho"
    assert readable("ciano", fire) == "ciano"


def _covers(tmp_path, count=2):
    video = tmp_path / "live.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=10",
                    "-t", "6", str(video)], check=True)
    ideas = [{"time": 1 + n, "text": f"CAPA *{n}*", "why": "x", "color": "laranja"} for n in range(count)]
    make_covers(video, ideas, ITEMS, tmp_path / "capas", "16:9")
    return tmp_path / "capas"


def test_cliques_seguidos_nao_estragam_as_capas(tmp_path):
    """06/12: trocar cor e fonte rápido gravou o capas.json duas vezes ao mesmo tempo e ele estragou."""
    from concurrent.futures import ThreadPoolExecutor
    from highlights.export.covers import load_covers, restyle_cover
    folder = _covers(tmp_path)
    colors = ["ciano", "vermelho", "amarelo", "branco"] * 3
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda c: restyle_cover(folder, 1, color=c), colors))
    data = json.loads((folder / "capas.json").read_text())
    assert len(data["covers"]) == 2 and data["covers"][0]["color"] in colors
    assert load_covers(folder)["covers"][1]["text"] == "CAPA *1*"


def test_capas_json_estragado_volta_sozinho(tmp_path):
    from highlights.export.covers import BACKUP, load_covers, restyle_cover
    folder = _covers(tmp_path)
    good = (folder / "capas.json").read_text()
    # Como no Windows: uma gravação curta (lista vazia) por cima do começo de uma longa.
    broken = '{\n "aspect": "16:9",\n "covers": [],\n "selected": 1\n}' + good[60:]
    (folder / "capas.json").write_text(broken)
    data = load_covers(folder)
    assert [c["text"] for c in data["covers"]] == ["CAPA *0*", "CAPA *1*"] and data["covers"][1]["color"] == "laranja"
    assert json.loads((folder / "capas.json").read_text())["covers"]  # e o arquivo já foi consertado
    restyle_cover(folder, 1, color="ciano")
    (folder / "capas.json").write_text("{quebrado")
    assert (folder / BACKUP).exists() and load_covers(folder)["covers"][0]["color"] == "laranja"  # volta à anterior boa


def test_capa_do_short_deixa_o_rodape_livre_para_o_titulo_do_youtube(tmp_path):
    import numpy as np
    from PIL import Image
    from highlights.export.covers import render_cover
    frame = tmp_path / "cena.jpg"
    Image.new("RGB", (1920, 1080), (90, 110, 130)).save(frame)
    # A base tem a mesma sombra, sem letra nenhuma (a capa sem texto do Modo Estilo não tem sombra).
    plain = np.asarray(Image.open(render_cover(frame, "", tmp_path / "a.jpg", "9:16", sub=[("", "pt")])), dtype=float)
    full = np.asarray(Image.open(render_cover(frame, "ENCAREI *SEM MORRER*", tmp_path / "b.jpg", "9:16",
                                              game="Onimusha: Way of the Sword")), dtype=float)
    diff = np.abs(full - plain).mean(axis=(1, 2))
    height = len(diff)
    assert diff[int(height * 0.78):].max() < 3  # título e views do feed ficam ali
    assert diff[int(height * 0.13):int(height * 0.32)].max() > 20  # o texto da capa, acima da faixa da cena
    assert diff[int(height * 0.36):int(height * 0.7)].max() < 3  # e nunca em cima da cena
    assert diff[int(height * 0.05):int(height * 0.1)].max() > 5  # o nome do jogo, no topo


def test_capa_do_short_anda_e_texto_sobe(tmp_path):
    """#45: mover o recorte da foto para os lados e o texto do Short para cima ou para baixo."""
    from highlights.export.covers import focus_range, load_covers, restyle_cover
    video = tmp_path / "live.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=10",
                    "-t", "6", str(video)], check=True)
    make_covers(video, [{"time": 1, "text": "BOSS *CAIU*", "why": "x", "focus": 0.98}], ITEMS, tmp_path / "capas", "9:16")
    folder = tmp_path / "capas"
    cover = lambda: load_covers(folder)["covers"][0]
    low, high = focus_range(Path(cover()["frame"]), "9:16")
    assert 0.2 < low < 0.3 and high == round(1 - low, 3)  # a faixa do Short mostra metade da largura
    before = Path(cover()["path"]).read_bytes()
    restyle_cover(folder, 1, move=-1)  # o foco da IA (0,98) passa do alcance: o primeiro clique já anda
    assert cover()["focus"] < high and Path(cover()["path"]).read_bytes() != before
    for _ in range(20):
        restyle_cover(folder, 1, move=-1)
    assert cover()["focus"] == low  # para na borda
    restyle_cover(folder, 1, level="alto")
    assert cover()["level"] == "alto" and cover()["text"] == "BOSS *CAIU*"
    restyle_cover(folder, 1, level="no teto")
    assert cover()["level"] == "meio"


def test_etiqueta_da_parte_nao_cobre_o_texto(tmp_path):
    """A etiqueta fica no topo, do lado do texto: o texto grande começa abaixo dela."""
    from PIL import Image, ImageChops

    from highlights.export.covers import render_cover
    frame = tmp_path / "cena.jpg"
    Image.new("RGB", (1920, 1080), (60, 60, 60)).save(frame)
    text = "VERGIL *DANTE MUST DIE*"
    with_tag = Image.open(render_cover(frame, text, tmp_path / "a.jpg", badge="MISSÃO 15", focus=0.2)).convert("L")
    empty = Image.open(render_cover(frame, "", tmp_path / "b.jpg", badge="MISSÃO 15", focus=0.2)).convert("L")
    box = ImageChops.difference(with_tag, empty).point(lambda v: 255 if v > 60 else 0).getbbox()
    assert box[1] >= with_tag.height * 0.175  # a etiqueta termina em 17,5% da altura
