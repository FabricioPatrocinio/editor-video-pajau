"""A ficha do pedido: a IA lê o texto livre uma vez e preenche campos que o código consegue obedecer.

Chamada pequena, só de texto, antes de qualquer análise. O que a pessoa ESCREVE vale mais do que o que está marcado
na tela ("faz um de 14 minutos" com 10 no campo = 14). Se algo mudou, a tela mostra antes de gastar com a análise.
"""
from __future__ import annotations

import json
from dataclasses import replace

from ..analysis.rules import asks_for_black, wanted
from ..export.transitions import TRANSITIONS
from . import usage as usage_ledger
from .config import load_ai_settings
from .providers import TextPart, get_provider

MAX_SECONDS = {"9:16": 180, "16:9": 3600}
DEFAULT_SECONDS = {"9:16": 45, "16:9": 600}
RULES = ["golpe sofrido", "morte"]
YES_NO = ["", "sim", "nao"]
CUTSCENES = ["encontro", "vitoria", "todas", "nenhuma"]

INTENT_PROMPT = f"""\
Você lê o pedido que um criador escreveu para um editor de vídeos de jogos e preenche uma ficha. Não edita nada.
Preencha SÓ o que ele disse. O que ele não disse fica vazio ("", 0, false ou lista vazia): nunca deduza nem complete.

- "formato": "9:16" se pede Short, Reels, TikTok ou vídeo vertical; "16:9" se pede vídeo longo, normal ou horizontal; senão "".
- "duracao_segundos": a duração pedida para CADA vídeo pronto, em segundos ("14 minutos" = 840, "entre 8 e 10 min" = 600).
  Só a duração do vídeo: tempos da live ("a partir dos 20 minutos"), de um trecho ou de uma luta não contam.
  Mínimo não é duração: "mais de 1 min" = 0.
- "inteiro": true se ele quer o vídeo contínuo, sem cortes no meio, só aparando o começo ou o fim ("apenas corta o final",
  "deixa o resto", "não corta no meio", "vídeo inteiro"). Pedir melhores momentos, ou UMA luta inteira da live, não é isso.
- "quantidade": quantos vídeos separados ele quer. Número de bosses, mortes ou momentos dentro de um vídeo não conta.
- "proibir": "golpe sofrido" se não quer o próprio personagem apanhando; "morte" se não quer o próprio personagem morrendo.
  "Corta onde tomo MUITO dano" ou "quando levo uma surra" não é "golpe sofrido": isso já sai sempre.
  Contar que não morreu ou não apanhou ("ganhei sem morrer") não é proibir. Morte do INIMIGO também não é.
- "proibir_outros": qualquer outra coisa que ele não quer ver, uma por item, em poucas palavras.
- "manter_tela_preta": true se ele quer uma cena em que a tela escurece ou fica preta.
- "comeco" e "fim": a cena com que o vídeo deve abrir e fechar, se ele disse, em poucas palavras e fiel ao texto.
- "ordem_da_live": true se ele pede ordem cronológica.
- "transicoes": só se ele falou de transição ou corte. Nomes possíveis: {", ".join(TRANSITIONS)}.
  "só corte seco" ou "sem transição" = ["corte"]. Transição que ele não quer = liste todas as outras.
- "cinematicas": as cenas do jogo (trailer, cutscene, cinemática) que ele quer: "encontro" (ao encontrar o boss), "vitoria" (ao
  terminar ou vencer a luta), "todas" (pede a história ou as cutscenes em geral), "nenhuma" (não quer).
  Jogar ou lutar "de forma cinematográfica" não é pedir cutscene.
- "mostrar_derrotas": true se ele QUER ver o próprio personagem apanhando, morrendo, falhando, passando susto ou raiva.
- "camera_lenta": "sim" se pede câmera lenta em algum golpe ou cena, "nao" se não quer; senão "".
- "tutorial": true se ele quer um vídeo que ENSINA uma mecânica, dica ou técnica ("ensinando", "tutorial", "como fazer",
  "dica de timing"). Só mostrar um golpe bonito não é tutorial. "mecanica": o que ensinar, em poucas palavras
  ("o timing do Issen", "o parry"); "" se não é tutorial.
- "modo_estilo": true se ele quer só jogada bonita, sem história nem texto por cima ("só estilo", "corte limpo",
  "mostrando habilidade", "combo sem interrupção", "gameplay limpa"). Só pedir as melhores lutas não é isso.
- "legenda", "zoom_reacoes", "gancho": "sim" ou "nao" se ele pediu ou dispensou; senão "".
  gancho = o texto grande no topo no começo do Short. "gancho_texto": as palavras exatas, se ele deu.

- "duvida": se uma frase do pedido pode ser lida de dois jeitos que mudam o vídeo (ex.: "não quero momentos assim apenas
  chegando em certo lugar ou mostrando a cinemática" pode ser proibir ou pedir essas cenas), a pergunta curta, na língua
  dele; senão "". "duvida_opcoes": as 2 leituras, curtas, na voz dele ("Quero as chegadas e a cinemática",
  "Não quero chegadas nem cinemática"). Enquanto houver dúvida, não ponha o assunto dela em "proibir_outros" nem em
  "cinematicas". Só pergunte o que muda o vídeo; erro de digitação ou detalhe pequeno não é dúvida.

O campo "ignorar" também vale para "proibir" e "proibir_outros". O "estilo_do_canal" vale só para transições, legenda,
zoom e gancho, e só se o pedido não disser o contrário.
"""

_TEXT, _LIST = {"type": "string"}, lambda options: {"type": "array", "items": {"type": "string", "enum": options}}
INTENT_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "formato": {"type": "string", "enum": ["", "9:16", "16:9"]},
        "duracao_segundos": {"type": "integer"},
        "inteiro": {"type": "boolean"},
        "quantidade": {"type": "integer"},
        "proibir": _LIST(RULES),
        "proibir_outros": {"type": "array", "items": _TEXT},
        "manter_tela_preta": {"type": "boolean"},
        "comeco": _TEXT, "fim": _TEXT,
        "ordem_da_live": {"type": "boolean"},
        "transicoes": _LIST(list(TRANSITIONS)),
        "cinematicas": _LIST(CUTSCENES),
        "mostrar_derrotas": {"type": "boolean"},
        "camera_lenta": {"type": "string", "enum": YES_NO},
        "legenda": {"type": "string", "enum": YES_NO},
        "zoom_reacoes": {"type": "string", "enum": YES_NO},
        "gancho": {"type": "string", "enum": YES_NO},
        "gancho_texto": _TEXT,
        "tutorial": {"type": "boolean"},
        "mecanica": _TEXT,
        "modo_estilo": {"type": "boolean"},
        "duvida": _TEXT,
        "duvida_opcoes": {"type": "array", "items": _TEXT},
    },
    "additionalProperties": False,
}
INTENT_SCHEMA["required"] = list(INTENT_SCHEMA["properties"])

EMPTY: dict = {"formato": "", "duracao_segundos": 0, "inteiro": False, "quantidade": 0, "proibir": [], "proibir_outros": [],
               "manter_tela_preta": False, "comeco": "", "fim": "", "ordem_da_live": False, "transicoes": [],
               "cinematicas": [], "mostrar_derrotas": False, "camera_lenta": "",
               "legenda": "", "zoom_reacoes": "", "gancho": "", "gancho_texto": "", "tutorial": False, "mecanica": "", "modo_estilo": False,
               "duvida": "", "duvida_opcoes": []}
INTENT_JSON = "Responda só com JSON, com todos estes campos: " + json.dumps(EMPTY, ensure_ascii=False)


def clean(raw: dict) -> dict:
    """Só campos conhecidos, com valores possíveis. O que vier errado vira "não disse"."""
    sheet = {**EMPTY, "proibir": [], "proibir_outros": [], "transicoes": [], "cinematicas": [], "duvida_opcoes": []}
    for name, empty in EMPTY.items():
        value = raw.get(name)
        if isinstance(empty, bool):
            sheet[name] = value is True
        elif isinstance(empty, int):
            sheet[name] = max(0, int(value)) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0
        elif isinstance(empty, list):
            items = [str(v).strip() for v in value if str(v).strip()] if isinstance(value, list) else []
            options = {"proibir": RULES, "transicoes": list(TRANSITIONS), "cinematicas": CUTSCENES}.get(name)
            sheet[name] = [v for v in dict.fromkeys(items) if options is None or v in options][:8]
        else:
            sheet[name] = str(value or "").strip()[:200]
    if sheet["formato"] not in ("", "9:16", "16:9"):
        sheet["formato"] = ""
    for name in ("legenda", "zoom_reacoes", "gancho", "camera_lenta"):
        if sheet[name] not in YES_NO:
            sheet[name] = ""
    if not sheet["duvida"] or len(sheet["duvida_opcoes"]) < 2:  # pergunta sem as duas respostas não ajuda
        sheet["duvida"], sheet["duvida_opcoes"] = "", []
    sheet["duvida_opcoes"] = sheet["duvida_opcoes"][:2]
    if sheet["tutorial"]:  # ensinar pede mostrar o erro (cedo demais, apanhou): não corta derrota
        sheet["mostrar_derrotas"] = True
    else:
        sheet["mecanica"] = ""
    return sheet


def apply_style(sheet: dict) -> dict:
    """Modo Estilo (#53): luta limpa, sem texto e sem interrupção. O que a pessoa pediu diferente continua valendo."""
    if not sheet.get("modo_estilo") or sheet["inteiro"] or sheet["tutorial"]:
        return {**sheet, "modo_estilo": False}
    quiet = {name: sheet[name] or "nao" for name in ("legenda", "zoom_reacoes")}
    return {**sheet, **quiet, "gancho": sheet["gancho"] or ("" if sheet["gancho_texto"] else "nao"),
            "proibir": sheet["proibir"] if sheet["mostrar_derrotas"] else list(RULES),
            "transicoes": sheet["transicoes"] or ["corte"], "cinematicas": sheet["cinematicas"] or ["nenhuma"]}


def read_request(request: str, avoid: str = "", style: str = "") -> tuple[dict, str]:
    """(ficha, uso de tokens). Sem nada escrito, nem chama a IA. A leitura por palavras (rules.py) sempre soma:
    se a IA deixar passar um "sem tomar dano", ele continua valendo."""
    local = {"proibir": [r for r in RULES if r in wanted(avoid, request)], "manter_tela_preta": asks_for_black(request)}
    if not (request.strip() or avoid.strip() or style.strip()):
        return clean({}), ""
    settings = load_ai_settings()
    if settings.effort:
        settings = replace(settings, effort="low")  # é só leitura: não precisa pensar muito
    try:
        usage_ledger.ensure_budget(settings.daily_limit_usd)
        result, usage = get_provider(settings).generate_plan(INTENT_PROMPT, [TextPart(json.dumps(
            {"pedido": request, "ignorar": avoid, "estilo_do_canal": style}, ensure_ascii=False))],
            INTENT_SCHEMA, INTENT_JSON)
        usage_ledger.record(usage)
    except Exception as error:
        from ..log import problem
        problem("ia.pedido", error)
        return {**clean(local), "aviso": f"⚠️ Não consegui ler o pedido antes da análise ({error}): "
                                         "valeram o formato e a duração da tela."}, ""
    sheet = clean(result)
    sheet["proibir"] = [r for r in RULES if r in sheet["proibir"] or r in local["proibir"]]
    sheet["manter_tela_preta"] = sheet["manter_tela_preta"] or local["manter_tela_preta"]
    return sheet, usage.text


def length_text(seconds: float) -> str:
    seconds = round(seconds)
    if seconds < 120:
        return f"{seconds} s"
    return f"{seconds // 60} min" + (f" {seconds % 60} s" if seconds % 60 else "")


def resolve(sheet: dict, aspect: str, seconds: float, count: int, length: float = 0.0,
            whole: bool = False) -> tuple[str, float, int, list[str]]:
    """Junta a ficha com a tela: o texto vence. Devolve também o que mudou, para a pessoa confirmar.
    `length` é a duração da gravação e `whole`, a chave "Sem cortes no meio" da tela."""
    changes = []
    if sheet["inteiro"]:  # sem cortes no meio: a duração é a do vídeo, e o campo da tela não conta
        chosen = sheet["formato"] or aspect
        limit = min(MAX_SECONDS[chosen], length or MAX_SECONDS[chosen])
        if not whole:
            changes.append("Sem cortes no meio: só aparo o começo e o fim. O campo de duração não conta.")
        if chosen != aspect:
            changes.append("Formato: você escreveu " + ("Short (vertical)." if chosen == "9:16" else "vídeo horizontal."))
        return chosen, float(min(limit, max(5, sheet["duracao_segundos"] or limit))), 1, changes
    chosen = sheet["formato"] or aspect
    if chosen != aspect:
        changes.append("Formato: você escreveu " + ("Short (vertical)" if chosen == "9:16" else "vídeo horizontal")
                       + ", a tela dizia " + ("Short." if aspect == "9:16" else "vídeo horizontal."))
        seconds = seconds if sheet["duracao_segundos"] else DEFAULT_SECONDS[chosen]
    asked = sheet["duracao_segundos"]
    if asked:
        allowed = max(5, min(MAX_SECONDS[chosen], asked))
        if allowed != asked:
            changes.append(f"Duração: você escreveu {length_text(asked)}, mas o limite desse formato é {length_text(allowed)}.")
        elif abs(asked - seconds) >= 1:
            changes.append(f"Duração: você escreveu {length_text(asked)}, o campo dizia {length_text(seconds)}.")
        seconds = allowed
    wants = sheet["quantidade"] or count
    if chosen != "9:16":
        if wants > 1 and sheet["quantidade"]:
            changes.append(f"Você pediu {wants} vídeos, mas por enquanto só dá para fazer vários de uma vez em Short. Vou fazer 1.")
        wants = 1
    elif wants != count:
        changes.append(f"Quantidade: você escreveu {wants}, o campo dizia {count}."
                       + (" O máximo por vez é 5." if wants > 5 else ""))
    return chosen, float(seconds), max(1, min(5, wants)), changes


def chips(sheet: dict, aspect: str, seconds: float, count: int = 1) -> list[str]:
    """A ficha em etiquetas curtas, para mostrar o que foi entendido."""
    from ..web.logic import TRANSITION_NAMES
    name = "📱 Short" if aspect == "9:16" else "🖥️ Vídeo"
    result = [f"{count} × {name}" if count > 1 else name,
              f"⏱️ {'até ' if sheet['inteiro'] else ''}{length_text(seconds)}"]
    if sheet["inteiro"]:
        result.append("🎵 sem cortes no meio")
    result += [{"golpe sofrido": "🚫 sem golpe sofrido", "morte": "🚫 sem mortes"}[rule] for rule in sheet["proibir"]]
    result += [f"🚫 {text}" for text in sheet["proibir_outros"]]
    if sheet["comeco"]:
        result.append(f"▶️ começa: {sheet['comeco']}")
    if sheet["fim"]:
        result.append(f"🏁 termina: {sheet['fim']}")
    if sheet["ordem_da_live"]:
        result.append("na ordem da live")
    if sheet["manter_tela_preta"]:
        result.append("mantém a tela preta")
    names = {"encontro": "ao encontrar o boss", "vitoria": "na vitória", "todas": "à vontade", "nenhuma": "nenhuma"}
    if sheet["cinematicas"]:
        result.append("🎬 cenas do jogo: " + ", ".join(names[c] for c in sheet["cinematicas"]))
    if sheet.get("tutorial"):
        result.append("🎓 tutorial" + (f": {sheet['mecanica']}" if sheet.get("mecanica") else ""))
    if sheet.get("modo_estilo"):
        result.append("⚔️ modo estilo")
    if sheet["mostrar_derrotas"]:
        result.append("mostra derrotas")
    if sheet["transicoes"]:
        result.append("✂️ " + ", ".join(TRANSITION_NAMES[t].lower() for t in sheet["transicoes"]))
    for field, text in (("legenda", "legenda"), ("zoom_reacoes", "zoom nas reações"), ("gancho", "gancho"),
                        ("camera_lenta", "câmera lenta")):
        if sheet[field]:
            result.append(("com " if sheet[field] == "sim" else "sem ") + text)
    return result


def for_planner(sheet: dict) -> str:
    """O que a ficha acrescenta ao pedido que vai para a IA montadora (as proibições vão no "ignorar")."""
    lines = []
    if sheet.get("inteiro"):
        lines.append("MONTAGEM CONTÍNUA, vence as regras de montagem: aprove UM único trecho, sem tirar nada do meio. Você só "
                     "escolhe \"start\" e \"end\". Tire apenas o que ele pediu para tirar no começo e no fim; o que ele não "
                     "mencionou fica (sem pedido para o começo, comece no primeiro segundo do candidato). "
                     "\"reservas\" vazia.")
    if sheet.get("comeco"):
        lines.append(f"O vídeo COMEÇA com: {sheet['comeco']}.")
    if sheet.get("fim"):
        lines.append(f"O vídeo TERMINA com: {sheet['fim']}.")
    if sheet.get("ordem_da_live"):
        lines.append("Ordem cronológica da live, obrigatória.")
    if sheet.get("cinematicas"):
        wants = {"encontro": "a do encontro com o boss (até 30 s)", "vitoria": "a da vitória (até 20 s)",
                 "todas": "as que contam a história, à vontade", "nenhuma": "nenhuma"}
        lines.append(f"Cenas do jogo (cutscenes) que ele quer: {', '.join(wants[c] for c in sheet['cinematicas'])}.")
    if sheet.get("tutorial"):
        lines.append(f"MODO TUTORIAL: o vídeo ENSINA {sheet.get('mecanica') or 'a mecânica do pedido'}. Escolha cenas em que "
                     "a mecânica aparece com clareza, de preferência um erro (cedo ou tarde demais) e depois o acerto, "
                     "na ordem que ensina. Cada cena com o lance inteiro: o sinal, a ação e o resultado.")
    if sheet.get("modo_estilo"):
        lines.append("MODO ESTILO, vence as regras de roteiro: só jogada bonita e limpa, para quem gosta de ver habilidade. "
                     "Trechos longos em que o jogador domina do começo ao fim (no vídeo longo, 20 a 60 s cada), sem história, "
                     "sem chegada a áreas, sem caminhada e sem cutscene. Comece no golpe mais bonito e termine no melhor final. "
                     "As sequências do OLHEIRO e de DOMÍNIO são as melhores candidatas.")
    if sheet.get("mostrar_derrotas"):
        lines.append("Ele QUER mostrar as próprias derrotas, sustos ou falhas: aqui elas são boas cenas.")
    if sheet.get("transicoes"):
        lines.append(f"Transições permitidas: {', '.join(sheet['transicoes'])}. Nenhuma outra.")
    return " ".join(lines)


def full_avoid(avoid: str, sheet: dict) -> str:
    """O campo Ignorar + o que o texto livre proíbe."""
    extra = [text for text in sheet.get("proibir_outros", []) if text.lower() not in avoid.lower()]
    extra += [{"golpe sofrido": "golpes sofridos pelo jogador", "morte": "mortes do jogador"}[rule]
              for rule in sheet.get("proibir", []) if rule not in wanted(avoid)]
    return "; ".join([avoid.strip()] * bool(avoid.strip()) + extra)
