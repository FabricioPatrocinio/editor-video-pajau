"""'1440p 60FPS' no título do vídeo longo: só quando a gravação é mesmo assim."""
import subprocess

from highlights.export.quality import source_label
from highlights.pipeline import quality_tag


def test_poe_no_fim_do_titulo_na_descricao_e_nas_tags_sem_estourar_100():
    long_title = "x" * 95
    pub = quality_tag({"titles": ["Benkei caiu na 21ª tentativa | Onimusha", long_title],
                       "description": "Luta épica.", "hashtags": ["#onimusha"]}, "1440p 60FPS")
    assert pub["titles"] == ["Benkei caiu na 21ª tentativa | Onimusha 1440p 60FPS", long_title]
    assert pub["description"].endswith("Gameplay em 1440p 60FPS.") and pub["hashtags"] == ["#onimusha", "#1440p", "#60fps"]
    assert quality_tag(pub, "1440p 60FPS") == pub  # não repete
    assert quality_tag({"titles": ["A"]}, "") == {"titles": ["A"]}  # gravação menor: nada muda


def test_so_gravacao_de_verdade_em_1440p_60(tmp_path):
    def video(name, size, rate):
        path = tmp_path / name
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={rate}",
                        "-t", "0.5", str(path)], check=True)
        return path
    assert source_label(video("a.mp4", "2560x1440", 60)) == "1440p 60FPS"
    assert source_label(video("b.mp4", "1920x1080", 60)) == ""
    assert source_label(video("c.mp4", "2560x1440", 30)) == ""
    assert source_label(tmp_path / "nao-existe.mp4") == ""


def test_gravacao_menor_perde_a_etiqueta_copiada():
    """16/12: vídeo 1080p da Twitch saiu com "1440p 60FPS", copiado dos títulos antigos do canal."""
    from highlights.pipeline import no_false_quality
    pub = {"titles": ["Benkei caiu na 4ª tentativa 1440p 60FPS", "Benkei | 1440p", "Benkei em chamas"], "hashtags": ["#Benkei", "#1440p"]}
    assert no_false_quality(pub, "") == {"titles": ["Benkei caiu na 4ª tentativa", "Benkei", "Benkei em chamas"], "hashtags": ["#Benkei"]}
    assert no_false_quality(pub, "1440p 60FPS") == pub
