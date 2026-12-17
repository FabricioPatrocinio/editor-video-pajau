"""O idioma do que é publicado (#55): português, inglês ou os dois. Cada canal escolhe o seu, em "Para qual canal?".

O idioma principal é o dos títulos, descrição, hashtags, gancho, capa e capítulos. Com dois idiomas, o segundo vai como
tradução do título e da descrição, e o YouTube mostra a cada pessoa a do idioma dela. As telas do Pajau, os motivos e os
avisos continuam em português. Português sozinho é o padrão e não muda nada nos pedidos à IA.
"""
from __future__ import annotations

CHOICES = {"pt": "Português", "en": "Inglês", "pt+en": "Português, com tradução em inglês",
           "en+pt": "Inglês, com tradução em português"}
NAMES = {"pt": "português", "en": "inglês"}
CODES = {"pt": "pt-BR", "en": "en"}  # como o YouTube chama cada um

ENGLISH = """
IDIOMA DA PUBLICAÇÃO: INGLÊS. Todo texto que o público lê sai em inglês natural, de quem joga: títulos, descrição, hashtags,
gancho ("hook"), o texto das capas e o nome de capítulo ("chapter") de TODOS os trechos, inclusive das reservas. Os exemplos em
português destas instruções mostram só o formato; o pedido e os títulos antigos do canal em português não mudam o idioma.
- Nome de boss, golpe, lugar e jogo fica como no jogo ("Issen", "Rasho-gan"). Passe o sentido, nunca palavra por palavra.
- A regra de honestidade vale igual: "no damage", "flawless", "untouched", "first try" só se for feito comprovado.
- Motivos, resumo, roteiro e "why" não são publicados: continuam em português.
"""


def main(choice: str) -> str:
    return choice.split("+")[0] if choice in CHOICES else "pt"


def second(choice: str) -> str:
    """O idioma da tradução, ou "" se é um só."""
    return choice.split("+")[1] if choice in CHOICES and "+" in choice else ""


def prompt(text: str, choice: str) -> str:
    """As instruções da IA no idioma da publicação. Em português, exatamente as mesmas."""
    if main(choice) != "en":
        return text
    return text.replace("em português do Brasil", "em inglês") + ENGLISH


def fallback_title(choice: str) -> str:
    return "Best moments" if main(choice) == "en" else "Melhores momentos"
