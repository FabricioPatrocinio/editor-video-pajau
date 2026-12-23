"""Estilo de capa por tipo de jogo: cada público clica num tipo de capa.

Tirado do que funciona nas capas dos canais grandes de cada nicho (pesquisa no vidIQ, dez/2026; ver o playbook da
skill canal-pajau). A IA de capas recebe as regras do perfil do jogo, e sem IA o perfil dá a fonte.
"cores" é a paleta do destaque em ordem de preferência: a capa nova não repete a cor das 2 últimas do mesmo jogo
(#64), para a grade do canal não ficar toda igual.
Para um jogo novo, ponha o nome em "jogos" do perfil que combina (ou crie um perfil) e diga no playbook o que mudou.
"""
from __future__ import annotations

import re
import unicodedata

PROFILES: dict[str, dict] = {
    "acao_estilosa": {
        "jogos": ["devil may cry", "dmc", "bayonetta", "ninja gaiden", "metal gear rising", "stellar blade",
                  "god of war", "nier", "hi-fi rush"],
        "publico": "fã de hack and slash que quer ver domínio e estilo: combo limpo, rank SSS, chefe humilhado",
        "regras": "O personagem grande e nítido, em pose de golpe ou embainhando a espada, com o efeito do golpe (azul, "
                  "vermelho) atrás. O rank de estilo (SSS, Smokin' Sexy Style) ou a barra de vida cheia na tela vale "
                  "como prova. Texto curtíssimo, 1 a 3 palavras, de domínio ou provocação (\"NEM ENCOSTOU\", "
                  "\"SSS\", \"HUMILHADO\"). Nada de horda pequena e longe: um assunto só.",
        "fonte": "anton", "cores": ["ciano", "amarelo", "laranja", "vermelho"], "palavras": 3,
    },
    "samurai": {
        "jogos": ["onimusha", "sekiro", "nioh", "ghost of tsushima", "rise of the ronin", "wo long", "way of the sword",
                  "trek to yomi", "katana"],
        "publico": "fã de jogo de samurai e duelo que quer ver o duelo decidido na lâmina",
        "regras": "Duelo: o herói e o chefe frente a frente, ou o instante do corte decisivo, faísca do choque de "
                  "espadas. Cena escura com fogo ou dourado (isso é a cena; a cor do texto quem dá é o rodízio). Texto de 2 a 4 palavras sobre o duelo ou o chefe "
                  "(o nome do chefe, \"UM CORTE\", \"DUELO FINAL\"). O rosto ou a máscara do chefe ajuda muito.",
        "fonte": "anton", "cores": ["amarelo", "laranja", "ciano", "vermelho"], "palavras": 4,
    },
    "souls": {
        "jogos": ["elden ring", "dark souls", "bloodborne", "lies of p", "lords of the fallen", "black myth", "wukong",
                  "demon's souls", "khazan"],
        "publico": "fã de soulslike que quer ver chefe difícil vencido",
        "regras": "O chefe ENORME e o personagem pequeno na frente dele dão a escala. Ou o chefe de frente, encarando. "
                  "Texto com o nome do chefe ou o desafio (\"SEM TOMAR DANO\" só se comprovado, \"NÍVEL 1\"). "
                  "Cores frias ou fogo, alto contraste.",
        "fonte": "anton", "cores": ["amarelo", "laranja", "ciano", "verde"], "palavras": 4,
    },
    "terror": {
        "jogos": ["resident evil", "silent hill", "dead space", "outlast", "alan wake", "the evil within", "amnesia",
                  "five nights"],
        "publico": "quem gosta de susto e tensão",
        "regras": "O monstro ou a ameaça de perto, de frente, rosto bem visível; cena escura com uma luz no assunto. "
                  "Texto curto de medo ou reação (\"NÃO OLHA\", \"CORRE\"), vermelho ou branco.",
        "fonte": "bangers", "cores": ["vermelho", "amarelo", "ciano"], "palavras": 3,
    },
    "geral": {
        "jogos": [],
        "publico": "quem joga esse jogo e quer ver a melhor jogada",
        "regras": "Um assunto que se reconhece num segundo, grande no quadro, no auge da ação. Texto de 2 a 4 palavras "
                  "que desperte curiosidade sem mentir.",
        "fonte": "anton", "cores": ["amarelo", "laranja", "ciano", "verde"], "palavras": 4,
    },
}


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", text).strip()


def profile(game: str) -> dict:
    """O perfil do jogo pelo nome (parte do nome basta: "Devil May Cry 5" acha "devil may cry")."""
    name = _plain(game)
    for key, data in PROFILES.items():
        if any(re.search(rf"(?<![a-z]){re.escape(_plain(g))}(?![a-z])", name) for g in data["jogos"]):
            return {"nome": key, **data}
    return {"nome": "geral", **PROFILES["geral"]}


def next_color(game: str, avoid: list[str] | tuple = ()) -> str:
    """A primeira cor da paleta do jogo que não está entre as últimas usadas."""
    colors = profile(game)["cores"]
    return next((c for c in colors if c not in avoid), colors[0])


def prompt(game: str) -> str:
    """As regras do público desse jogo, para a IA de capas."""
    data = profile(game)
    return (f"\nPúblico deste jogo ({game or 'jogo'}): {data['publico']}.\nO que esse público clica: {data['regras']}\n"
            f"No máximo {data['palavras']} palavras de texto.")
