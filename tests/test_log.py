"""O registro de erros: guarda o que ajuda a achar falhas, nunca as chaves, e nunca quebra o Pajau."""
from highlights import log


def test_guarda_o_erro_com_o_detalhe_e_sem_segredo():
    try:
        raise RuntimeError("falhou com Bearer abcdef123456 e client_secret=segredo-grande")
    except RuntimeError as error:
        log.problem("youtube.publicar", error, pasta="live-01")
    found = log.read()[0]
    assert found["onde"] == "youtube.publicar" and found["pasta"] == "live-01" and found["tipo"] == "RuntimeError"
    assert "abcdef123456" not in str(found) and "segredo-grande" not in str(found) and "test_log.py" in found["detalhe"]


def test_avisos_so_os_com_alerta_e_arquivo_nao_cresce_sem_fim(monkeypatch):
    log.warnings("gerar vídeo", ["Diretor: 1.000 tokens", "⚠️ Não achei a barra de vida neste jogo"], pasta="x")
    found = log.read()
    assert len(found) == 1 and found[0]["nivel"] == "aviso" and "barra de vida" in found[0]["mensagem"]
    monkeypatch.setattr(log, "LIMIT", 10)
    log.problem("a", "primeiro")
    log.problem("b", "segundo")
    assert (log.FOLDER / "erros-antigo.jsonl").exists() and log.read()[0]["onde"] == "b"


def test_registro_quebrado_nao_derruba_nada(monkeypatch, tmp_path):
    blocked = tmp_path / "arquivo"
    blocked.write_text("não é pasta")
    monkeypatch.setattr(log, "FOLDER", blocked / "logs")
    log.problem("x", "não pode explodir")  # só não grava
