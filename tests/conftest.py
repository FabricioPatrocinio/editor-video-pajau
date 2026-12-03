import pytest


@pytest.fixture(autouse=True)
def own_requests_file(tmp_path, monkeypatch):
    """Os testes não mexem nos pedidos guardados de verdade."""
    from highlights.web import history
    monkeypatch.setattr(history, "REQUESTS_FILE", tmp_path / "pedidos-de-teste.json")
