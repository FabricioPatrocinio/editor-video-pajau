"""A agenda usa a hora da internet quando o relógio do PC está errado."""
import time
from email.utils import formatdate

import pytest

from highlights import realtime


@pytest.fixture
def server(monkeypatch):
    """Um servidor que responde com o relógio `ahead` segundos à frente do PC."""
    import importlib
    real = importlib.reload(realtime)  # tira o remendo do conftest só neste arquivo
    state = {"ahead": 0.0, "calls": 0}

    class Answer:
        @property
        def headers(self):
            return {"date": formatdate(time.time() + state["ahead"], usegmt=True)}

    def head(url, timeout):
        state["calls"] += 1
        if state.get("off"):
            raise OSError("sem internet")
        return Answer()

    monkeypatch.setattr(real.httpx, "head", head)
    real._STATE.update(diferenca=0.0, lido=None)
    yield real, state
    real._STATE.update(diferenca=0.0, lido=None)


def test_pc_atrasado(server):
    real, state = server
    state["ahead"] = 3 * 3600  # PC 3 h atrasado
    assert abs(real.offset() - 3 * 3600) < 3
    assert abs((real.real_now().timestamp() - time.time()) - 3 * 3600) < 3
    assert "3 h 0 min atrasado" in real.warning()
    real.offset()
    assert state["calls"] == 1  # guarda por 10 minutos


def test_relogio_certo_sem_aviso(server):
    real, state = server
    assert real.offset() == 0.0 and real.warning() == ""


def test_sem_internet_usa_o_pc(server):
    real, state = server
    state["off"] = True
    assert real.offset() == 0.0 and real.warning() == ""

