import pytest


@pytest.fixture(autouse=True)
def own_files(tmp_path, monkeypatch):
    """Os testes não mexem nos pedidos, canais e estilo guardados de verdade."""
    from highlights import channel, tiktok, youtube
    from highlights.ai import quota, style, usage
    from highlights.web import history
    monkeypatch.setattr(history, "REQUESTS_FILE", tmp_path / "pedidos-de-teste.json")
    monkeypatch.setattr(youtube, "FILE", tmp_path / "youtube-de-teste.json")
    monkeypatch.setattr(youtube, "WAIT", 0.0)
    monkeypatch.setattr(tiktok, "FILE", tmp_path / "tiktok-de-teste.json")
    from highlights import log
    from highlights import learn
    monkeypatch.setattr(learn, "SUMMARY", tmp_path / "aprendizado-de-teste.json")
    monkeypatch.setattr(learn, "TESTS", tmp_path / "testes-de-teste.json")
    from highlights import references
    monkeypatch.setattr(references, "FILE", tmp_path / "referencias-de-teste.json")
    monkeypatch.setattr(log, "FOLDER", tmp_path / "logs-de-teste")
    monkeypatch.setattr(tiktok, "WAIT", 0.0)
    monkeypatch.setattr(youtube, "channel_agenda", lambda channel: [])  # nunca lê o canal de verdade
    monkeypatch.setattr(channel, "CHANNELS_FILE", tmp_path / "canais-de-teste.json")
    monkeypatch.setattr(style, "STYLE_FILE", tmp_path / "estilo-de-teste.json")
    monkeypatch.setattr(usage, "LEDGER", tmp_path / "uso-de-teste.json")
    monkeypatch.setattr(quota, "_ask_claude_code", lambda: [])
    monkeypatch.setattr(quota, "_cache", {"em": 0.0, "barras": []})
    from highlights import realtime
    monkeypatch.setattr(realtime, "offset", lambda: 0.0)  # nunca pergunta a hora à internet
    monkeypatch.setenv("PAJAU_ENQUADRAR", "0")
    monkeypatch.setenv("PAJAU_JURADO", "0")  # o jurado do Short pergunta à IA: só nos testes dele
    monkeypatch.setenv("PAJAU_BARRA_BOSS", "0")  # a barra do boss pergunta à IA: só nos testes dela  # câmera inteligente: nunca chama a IA de verdade
    monkeypatch.setenv("PAJAU_QUEM", "0")  # quem é quem e olheiro perguntam à IA: só nos testes deles
    monkeypatch.setenv("PAJAU_OLHEIRO", "0")
    from highlights.ai import who
    monkeypatch.setattr(who, "MEMORY", tmp_path / "personagens-de-teste.json")
