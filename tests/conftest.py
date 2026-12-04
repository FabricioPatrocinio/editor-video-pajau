import pytest


@pytest.fixture(autouse=True)
def own_files(tmp_path, monkeypatch):
    """Os testes não mexem nos pedidos, canais e estilo guardados de verdade."""
    from highlights import channel, youtube
    from highlights.ai import quota, style, usage
    from highlights.web import history
    monkeypatch.setattr(history, "REQUESTS_FILE", tmp_path / "pedidos-de-teste.json")
    monkeypatch.setattr(youtube, "FILE", tmp_path / "youtube-de-teste.json")
    monkeypatch.setattr(youtube, "WAIT", 0.0)
    monkeypatch.setattr(channel, "CHANNELS_FILE", tmp_path / "canais-de-teste.json")
    monkeypatch.setattr(style, "STYLE_FILE", tmp_path / "estilo-de-teste.json")
    monkeypatch.setattr(usage, "LEDGER", tmp_path / "uso-de-teste.json")
    monkeypatch.setattr(quota, "_ask_claude_code", lambda: [])
    monkeypatch.setattr(quota, "_cache", {"em": 0.0, "barras": []})
