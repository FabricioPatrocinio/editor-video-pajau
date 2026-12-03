import pytest


@pytest.fixture(autouse=True)
def own_files(tmp_path, monkeypatch):
    """Os testes não mexem nos pedidos, canais e estilo guardados de verdade."""
    from highlights import channel
    from highlights.ai import style
    from highlights.web import history
    monkeypatch.setattr(history, "REQUESTS_FILE", tmp_path / "pedidos-de-teste.json")
    monkeypatch.setattr(channel, "CHANNELS_FILE", tmp_path / "canais-de-teste.json")
    monkeypatch.setattr(style, "STYLE_FILE", tmp_path / "estilo-de-teste.json")
