"""Câmera inteligente do Short e legenda sem palavras inventadas."""
import subprocess
from types import SimpleNamespace

from highlights.ai import framing as framing_ai
from highlights.analysis import transcribe
from highlights.export import framing
from highlights.export.shorts import DEFAULTS, vertical_graph

box = lambda x, y, w=0.06, h=0.2: {"x": x - w / 2, "y": y - h / 2, "w": w, "h": h}


def test_segue_jogador_e_alvo_sem_tremer():
    shaky = [{"t": t * 1.5, "jogador": box(0.40 + 0.01 * (t % 2), 0.6), "alvo": box(0.50, 0.5, 0.15, 0.3)} for t in range(6)]
    assert len({k[1] for k in framing.path(shaky, 0.42)}) == 1  # oscilação pequena: a câmera fica parada
    moved = shaky[:3] + [{"t": t * 1.5, "jogador": box(0.70, 0.6), "alvo": box(0.80, 0.5, 0.15, 0.3)} for t in range(3, 6)]
    keys = framing.path(moved, 0.42)
    assert keys[0][1] < 0.5 and keys[-1][1] > 0.7
    assert all(k[3] <= framing.BASE_MIN + 1e-3 for k in keys)  # cabem: nunca mais aberto que o recorte de sempre


def test_golpe_largo_abre_a_camera_antes_e_fecha_depois():
    close = lambda t: {"t": t, "jogador": box(0.45, 0.6), "alvo": box(0.55, 0.5, 0.15, 0.3)}
    far = {"t": 4.5, "jogador": box(0.25, 0.6), "alvo": box(0.70, 0.5, 0.2, 0.4)}
    x, _, shown = framing._target(far, 0.5)
    assert 0.6 < shown <= framing.OPEN_MAX and abs(x - 0.5) < 0.05  # a proporção alarga e mostra os dois
    keys = framing.path([close(0), close(1.5), close(3.0), far, close(6.0), close(7.5), close(9.0)], 0.42)
    widths = {t: w for t, _, _, w in keys}
    assert widths[3.0] > 0.55 and widths[4.5] > 0.55  # já abre na foto de antes do golpe
    assert widths[0] <= 0.5 + 1e-3 and widths[9.0] <= 0.5 + 1e-3  # e volta ao recorte de sempre
    assert framing.opened(keys, 0.42, 4.5) and not framing.opened(keys, 0.42, 0.0)
    assert framing.path([{"t": t, "jogador": None, "alvo": None} for t in range(4)], 0.42) is None


def test_boss_enorme_nao_vira_faixa_e_o_jogador_fica_no_quadro():
    """20/12/2026: com boss gigante a câmera abria a cena inteira e o jogo virava uma faixa fina."""
    huge = {"t": 0, "jogador": box(0.15, 0.7), "alvo": {"x": 0.1, "y": 0.0, "w": 0.9, "h": 0.9}}
    x, _, shown = framing._target(huge, 0.5)
    assert shown == framing.OPEN_MAX
    left = x - shown / 2
    assert left <= huge["jogador"]["x"] and huge["jogador"]["x"] + huge["jogador"]["w"] <= left + shown


def test_filtro_da_camera_inteligente_roda_no_ffmpeg(tmp_path):
    keys = [(0.0, 0.3, 0.5, 0.42), (1.0, 0.5, 0.5, 1.0), (2.0, 0.6, 0.55, 0.35)]
    graph = vertical_graph(640, 360, {**DEFAULTS, "zoom": 85}, 0.5, keys)
    assert "eval=frame" in graph
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=10", "-t", "2.5",
                    "-filter_complex", graph, "-map", "[v]", str(tmp_path / "s.mp4")], check=True)
    size = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0",
                           str(tmp_path / "s.mp4")], capture_output=True, text=True).stdout.strip()
    assert size == "1440,2560"


def test_ia_marca_uma_vez_e_guarda(tmp_path, monkeypatch):
    video = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=5", "-t", "4",
                    str(video)], check=True)
    calls = []

    class Provider:
        def generate_plan(self, system, parts, schema, hint):
            calls.append(parts)
            return {"trechos": [{"trecho": 1, "fotos": [{"t": 0.3, "jogador": box(0.4, 0.5), "alvo": {"x": 0, "y": 0, "w": 0, "h": 0}},
                                                        {"t": 99, "jogador": box(0.4, 0.5), "alvo": box(0.6, 0.5)}]}]}, \
                SimpleNamespace(text="uso")
    monkeypatch.setattr(framing_ai, "get_provider", lambda settings: Provider())
    monkeypatch.setattr(framing_ai.usage_ledger, "ensure_budget", lambda limit: None)
    monkeypatch.setattr(framing_ai.usage_ledger, "record", lambda usage: None)
    marks, used = framing_ai.mark(video, [(0.0, 3.0)], tmp_path)
    assert used == "uso" and len(marks["0.00-3.00"]) == 1 and marks["0.00-3.00"][0]["alvo"] is None  # t=99 fora do trecho
    assert framing_ai.mark(video, [(0.0, 3.0)], tmp_path) == (marks, "") and len(calls) == 1


def test_legenda_tira_frase_inventada_e_junta_hifen(monkeypatch):
    word = lambda text, p, at=0.0: SimpleNamespace(word=text, probability=p, start=at, end=at + 0.3)
    segments = [SimpleNamespace(text="Vinga-se!", avg_logprob=-0.3, words=[word(" Vinga", 0.9), word("-se!", 0.9, 0.3)]),
                SimpleNamespace(text="Dos ovos.", avg_logprob=-0.7, words=[word(" Dos", 0.2), word(" ovos.", 0.8)]),
                SimpleNamespace(text="Tchau!", avg_logprob=-1.04, words=[word(" Tchau!", 0.9)])]
    model = SimpleNamespace(transcribe=lambda samples, **options: (iter(segments), None))
    monkeypatch.setattr(transcribe, "_load_model", lambda size=None: model)
    monkeypatch.setattr(transcribe.subprocess if hasattr(transcribe, "subprocess") else __import__("subprocess"), "run",
                        lambda *a, **k: SimpleNamespace(stdout=b"\x01\x00" * 1600))
    assert [w[2] for w in transcribe.transcribe_words("x.mp4", 0, 1)] == ["Vinga-se!"]


def _moving(count=60, hide=()):
    """Quadros 320x180 com um quadrado texturizado andando 2 px por quadro (some nos quadros de `hide`)."""
    import numpy as np
    from highlights.export import track
    rng = np.random.default_rng(1)
    patch = rng.integers(80, 255, (24, 16)).astype(np.float32)
    frames = np.full((count, track.SIZE[1], track.SIZE[0]), 30.0, np.float32)
    frames += rng.normal(0, 3, frames.shape).astype(np.float32)
    for i in range(count):
        if i not in hide:
            x = 40 + 2 * i
            frames[i, 80:104, x:x + 16] = patch
    return frames


def test_rastreio_segue_entre_as_fotos_da_ia():
    """#46: entre duas fotos marcadas, o PC acha o jogador quadro a quadro."""
    from highlights.export import track
    at = lambda i: {"x": (40 + 2 * i) / 320, "y": 80 / 180, "w": 16 / 320, "h": 24 / 180}
    marks = [{"t": 0.0, "jogador": at(0), "alvo": None}, {"t": 5.0, "jogador": at(50), "alvo": None}]
    dense = track.propagate(_moving(), marks)
    assert len(dense) == 60 and all(m["jogador"] for m in dense)
    assert abs(dense[25]["jogador"]["x"] - at(25)["x"]) < 0.01  # no meio, longe das duas fotos
    # Some por meio segundo (clarão): a caixa liga os dois lados. Por 3 s: incerto, e só ali a câmera abre.
    short = track.propagate(_moving(hide=range(20, 25)), marks)
    assert all(m["jogador"] for m in short) and not any(m.get("incerto") for m in short)
    long = track.propagate(_moving(hide=range(10, 42)), marks)
    lost = [m for m in long if m.get("incerto")]
    assert lost and all(not m["jogador"] for m in lost)
    keys = framing.path(long, 0.42)
    assert max(k[3] for k in keys) == framing.LOST_OPEN and min(k[3] for k in keys) < 0.5  # abre no buraco, fecha fora dele


def test_parado_e_perto_aproxima():
    """27/12/2026: o zoom estava travado em 1.0. Jogador e inimigo juntos e parados: a câmera chega perto."""
    still = [{"t": t * 0.1, "jogador": box(0.48, 0.6, 0.04, 0.12), "alvo": box(0.53, 0.6, 0.04, 0.12)} for t in range(30)]
    keys = framing.path(still, 0.42)
    assert max(k[3] for k in keys) < 0.33  # enche a tela
    assert len(keys) <= 8  # um ponto a cada 0,5 s para o FFmpeg


def test_correndo_nao_aproxima():
    run = [{"t": t * 0.1, "jogador": box(0.2 + 0.015 * t, 0.6, 0.04, 0.12), "alvo": None} for t in range(40)]
    assert min(k[3] for k in framing.path(run, 0.42)) >= framing.BASE_MIN - 1e-3


def test_pose_chega_perto_do_personagem_e_volta():
    """Provocação: fecha no personagem, mesmo com boss enorme atrás, e abre de novo quando a luta volta."""
    huge = {"x": 0.35, "y": 0.0, "w": 0.6, "h": 0.9}
    marks = [{"t": t * 0.1, "jogador": box(0.45 + 0.004 * (t % 9), 0.6, 0.07, 0.3), "alvo": huge,
              **({"pose": True} if 30 <= t < 60 else {})} for t in range(90)]
    keys = framing.path(marks, 0.42)
    close = [k for k in keys if 4.0 <= k[0] <= 5.0]
    assert close and all(k[3] <= 0.32 for k in close)
    for _, x, _, shown in close:  # o jogador inteiro no quadro
        assert x - shown / 2 <= 0.415 and x + shown / 2 >= 0.52
    assert keys[0][3] > 0.6 and keys[-1][3] > 0.6


def test_pose_com_rastreio_perdido_continua_perto():
    """No fim do Urizen a câmera abria no meio da pose porque o rastreio perdia o Vergil."""
    marks = [{"t": t * 0.1, "jogador": None if 12 <= t < 30 else box(0.45, 0.6, 0.07, 0.3), "alvo": None, "pose": True,
              **({"incerto": True} if 12 <= t < 30 else {})} for t in range(45)]
    assert max(k[3] for k in framing.path(marks, 0.42)) <= 0.32


def test_pose_nao_abre_e_fecha_quando_o_boss_muda_de_tamanho():
    """Cerberus caindo: a caixa do boss encolhia e a câmera abria e fechava no meio da pose."""
    marks = [{"t": t * 0.1, "jogador": box(0.45, 0.7, 0.06, 0.3), "pose": True,
              "alvo": {"x": 0.3, "y": 0.1, "w": 0.3 if 15 <= t < 30 else 0.6, "h": 0.7}} for t in range(45)]
    widths = [k[3] for k in framing.path(marks, 0.42)]
    assert max(widths) - min(widths) < 0.03


def test_pose_de_um_instante_nao_fecha():
    """Zoom que entra e sai toda hora cansa: pose de meio segundo não mexe na câmera."""
    marks = [{"t": t * 0.1, "jogador": box(0.3 + 0.01 * t, 0.6, 0.07, 0.3), "alvo": None,
              **({"pose": True} if 20 <= t < 25 else {})} for t in range(45)]
    assert min(k[3] for k in framing.path(marks, 0.42)) >= framing.BASE_MIN - 1e-3


def test_pose_com_inimigo_que_cabe_mostra_os_dois():
    x, _, shown = framing._target({"jogador": box(0.45, 0.6), "alvo": box(0.6, 0.5, 0.1, 0.4), "pose": True}, 0.45)
    assert shown <= 0.45 and x - shown / 2 <= 0.42 and x + shown / 2 >= 0.65


def test_rastreio_leva_a_pose_para_os_quadros_vizinhos():
    from highlights.export import track
    at = lambda i: {"x": (40 + 2 * i) / 320, "y": 80 / 180, "w": 16 / 320, "h": 24 / 180}
    dense = track.propagate(_moving(), [{"t": 0.0, "jogador": at(0), "alvo": None},
                                        {"t": 5.0, "jogador": at(50), "alvo": None, "pose": True}])
    assert not dense[10].get("pose") and dense[45].get("pose")
