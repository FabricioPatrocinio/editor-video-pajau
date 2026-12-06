"""O canal: só dados públicos, e nunca trava o vídeo se o YouTube não responder."""
import pytest
from fastapi.testclient import TestClient

from highlights import channel
from highlights.web import app as web

ID = "UC" + "a" * 22


def fake_tab(url, tab):
    name = url.rsplit("@")[-1]
    return {"channel": name, "uploader_id": f"@{name}", "description": "Jogos de ação", "channel_follower_count": 38,
            "entries": [{"title": f"{tab} {i}", "view_count": i} for i in range(15)]}


@pytest.mark.parametrize("text,url", [
    ("@Pajau", "@Pajau"), ("https://www.youtube.com/@Pajau/shorts", "@Pajau"),
    ("youtube.com/@Pajau?si=x", "@Pajau"), (f"https://studio.youtube.com/channel/{ID}/videos", f"channel/{ID}")])
def test_enderecos_aceitos(text, url):
    assert channel.channel_url(text) == f"https://www.youtube.com/{url}"


@pytest.mark.parametrize("text", ["", "https://site.com/@Pajau", "http://127.0.0.1/@x", "youtube.com", "Pajau", "meu canal legal"])
def test_enderecos_recusados(text):
    assert channel.channel_url(text) == ""


def test_cada_canal_tem_o_seu_contexto_no_formato_certo(monkeypatch):
    assert channel.channel_prompt(channel.get_channel(""), "9:16") == ""
    monkeypatch.setattr(channel, "_tab", fake_tab)
    games, food = channel.save_channel("@Pajau", ""), channel.save_channel("Cozinha", "Receitas fáceis")
    text = channel.channel_prompt(games, "9:16")
    assert "Jogos de ação" in text and "shorts 14 (14 views)" in text and "videos" not in text
    assert "videos 0" in channel.channel_prompt(games, "16:9")
    text = channel.channel_prompt(food, "9:16")
    assert "Receitas fáceis" in text and "Pajau" not in text and "views" not in text


def test_mesmo_canal_nao_duplica_e_editar_texto_nao_le_de_novo(monkeypatch):
    monkeypatch.setattr(channel, "_tab", fake_tab)
    first, other = channel.save_channel("@Pajau", "Bosses"), channel.save_channel("@Outro", "")
    assert channel.save_channel("youtube.com/@pajau/shorts", "Lutas")["id"] == first["id"]
    monkeypatch.setattr(channel, "_tab", lambda *a: 1 / 0)
    channel.save_channel("@Outro", "Corridas", other["id"])
    assert [(c["nome"], c["sobre"]) for c in channel.channels()] == [("pajau", "Lutas"), ("Outro", "Corridas")]
    channel.remove_channel(other["id"])
    assert channel.last_used() == "" and len(channel.channels()) == 1


def test_sem_internet_fica_com_os_numeros_antigos(monkeypatch):
    monkeypatch.setattr(channel, "_tab", fake_tab)
    key = channel.save_channel("@Pajau", "Do meu jeito")["id"]
    monkeypatch.setattr(channel, "DAY", -1)
    monkeypatch.setattr(channel, "_tab", lambda *a: 1 / 0)
    assert channel.refresh(key)["nome"] == "Pajau"
    monkeypatch.setattr(channel, "_tab", lambda url, tab: {**fake_tab(url, tab), "channel_follower_count": 50})
    assert channel.refresh(key)["sobre"] == "Do meu jeito" and channel.get_channel(key)["inscritos"] == 50


def test_tela_pergunta_salva_explica_o_erro_e_lembra_o_ultimo(monkeypatch):
    client = TestClient(web.app)
    home = client.get("/").text
    assert "Para qual canal?" in home and 'name="canal_quem"' in home
    for who, about, problem in [("http://site.com/x", "", "não parece um canal"), ("", "Bosses", "Faltou o @"),
                                ("Canal novo", "", "conte do que é")]:
        assert problem in client.post("/canais", data={"canal_quem": who, "canal_sobre": about}).text
    monkeypatch.setattr(channel, "_tab", fake_tab)
    saved = client.post("/canais", data={"canal_quem": "@Pajau", "canal_sobre": "Bosses"}).text
    assert "38 inscritos" in saved and "Bosses" in saved and 'name="canal_quem"' not in saved
    key = channel.last_used()
    assert f'value="{key}" autocomplete="off" checked' in client.get("/").text
    assert "Remover" in client.get(f"/canais?canal={key}&painel=editar").text
    assert "Pajau" not in client.post("/canais/remover", data={"canal_id": key}).text


def test_meu_estilo_que_era_a_descricao_do_canal_muda_de_lugar():
    from highlights.ai.style import load_style, save_style_text
    save_style_text("Jogos de ação")
    client = TestClient(web.app)
    assert 'value="Jogos de ação"' in client.get("/").text
    answer = client.post("/canais", data={"canal_quem": "Meu canal", "canal_sobre": "Jogos de ação"}).text
    assert load_style()["estilo"] == "" and 'hx-swap-oob="true"' in answer
    save_style_text("Cortes secos")  # com canal cadastrado, "Meu estilo" fica onde está
    client.post("/canais", data={"canal_quem": "Outro", "canal_sobre": "Cortes secos"})
    assert load_style()["estilo"] == "Cortes secos"


def test_o_video_que_se_destacou_vira_exemplo_e_a_live_inteira_nao_entra():
    from highlights.channel import channel_prompt
    post = lambda title, per_day, seconds: {"titulo": title, "por_dia": per_day, "dias": 1, "segundos": seconds,
                                            "likes": 0, "comentarios": 0}
    channel = {"nome": "Canal", "inscritos": 0, "sobre": "", "videos": [], "shorts": [],
               "desempenho": [post("Caiu na 21ª tentativa", 28, 391), post("Revanche", 10, 370),
                              post("Boss Fight #1", 2, 700), post("AO VIVO", 90, 9000)]}
    text = channel_prompt(channel, "16:9")
    assert '"Caiu na 21ª tentativa" foi bem melhor' in text and "AO VIVO" not in text
    channel["desempenho"][1]["por_dia"] = 20
    assert "bem melhor" not in channel_prompt(channel, "16:9")
