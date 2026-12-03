"""O medidor de uso: lê o que o Claude Code informa e nunca inventa número."""
from datetime import datetime

from fastapi.testclient import TestClient

from highlights.ai import quota, usage
from highlights.ai.config import load_ai_settings
from highlights.web import app as web

TEXT = """You are currently using your subscription to power your Claude Code usage

Current session: 87% used · resets Dec 3, 12:39pm (America/Fortaleza)
Current week (all models): 23% used · resets Dec 6, 1:59pm (America/Fortaleza)
Current week (Opus): 5% used

Last 24h · 168 requests"""


def test_le_as_porcentagens_e_quando_renova():
    session, week, opus = quota.read_plan(TEXT, datetime(2026, 12, 3, 11))
    assert session == {"nome": "Sessão de 5 horas", "usado": 87, "renova": "hoje às 12:39"}
    assert week["renova"] == "em 06/12 às 13:59" and week["nome"] == "Semana"
    assert opus["nome"] == "Semana (Opus)" and opus["renova"] == ""
    assert quota._when("Jan 1, 12am (UTC)", datetime(2026, 12, 31)) == "amanhã às 00:00"
    assert quota._when("in 2 hours", datetime.now()) == "in 2 hours"
    assert quota.read_plan("formato novo") == []


def test_tela_da_assinatura_avisa_quando_esta_acabando(monkeypatch):
    monkeypatch.setenv("PAJAU_USE_CLAUDE", "true")
    monkeypatch.setenv("PAJAU_CLAUDE_VIA", "assinatura")
    client = TestClient(web.app)
    assert "não informou" in client.get("/uso").text
    quota._cache["em"] = 0.0
    monkeypatch.setattr(quota, "_ask_claude_code", lambda: quota.read_plan(TEXT))
    usage.record(usage.Usage(100000, 2500, subscription=True, cache_read=20000))
    text = client.get("/uso").text
    assert "87% usado" in text and "resta 13%" in text and "Pode acabar" in text and "120.000 tokens lidos" in text
    assert 'hx-get="/uso"' in client.get("/").text


def test_api_mostra_o_gasto_do_dia_contra_o_limite(monkeypatch):
    for name, value in {"PAJAU_USE_CLAUDE": "false", "OPENAI_API_KEY": "x", "PAJAU_AI_DAILY_LIMIT_USD": "2",
                        "OPENAI_MODEL": "modelo-novo"}.items():
        monkeypatch.setenv(name, value)
    usage.record(usage.Usage(1000, 10, cost_usd=0.5))
    usage.record(usage.Usage(1000, 10))  # sem preço conhecido: conta os tokens, não inventa dólar
    state = quota.status(load_ai_settings())
    assert state["barras"][0]["usado"] == 25 and state["hoje"] == {"chamadas": 2, "entrada": 2000, "saida": 20}
    text = TestClient(web.app).get("/uso").text
    assert "US$ 0.50 de US$ 2.00" in text and "platform.openai.com" in text and "Não sei o preço" in text
