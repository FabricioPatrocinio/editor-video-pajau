"""Aprender com o canal: a curva de retenção de cada vídeo publicado, cruzada com a edição que o Pajau fez.

O Pajau sabe o que estava na tela em cada segundo do vídeo final (gancho, cada trecho, câmera lenta, zoom, transição,
cutscene). A API de estatísticas do YouTube diz quantos ainda assistiam em cada ponto (100 pontos por vídeo, com quem
reviu um trecho). Juntando os dois dá para ver o que segura e o que faz sair. Poucos vídeos dão pista, não certeza:
cada lição diz em quantos vídeos apareceu, e só vira lição o que se repete em 3 ou mais.
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

from . import youtube
from .export.effects import extra, moment, moved, sections
from .export.transitions import TRANSITIONS

ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
FILE = "desempenho.json"  # na pasta de cada corte publicado
SUMMARY = Path("data") / "aprendizado.json"
FRESH = 12 * 3600  # o YouTube atualiza as estatísticas uma vez por dia: ler mais que isso é gastar à toa
MIN_VIDEOS = 3
TOTALS = "views,engagedViews,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,shares,comments,subscribersGained"
SOURCES = {"SHORTS": "feed de Shorts", "YT_SEARCH": "busca", "RELATED_VIDEO": "sugeridos", "SUBSCRIBER": "inscritos",
           "YT_CHANNEL": "página do canal", "EXT_URL": "links de fora", "HASHTAGS": "hashtags", "PLAYLIST": "playlists",
           "NOTIFICATION": "notificações", "END_SCREEN": "tela final", "YT_OTHER_PAGE": "outras páginas do YouTube",
           "NO_LINK_OTHER": "direto", "SOUND_PAGE": "página do som"}
RECONNECT = ("Falta a permissão de estatísticas (só leitura). Clique em \"Dar permissão de estatísticas\" aqui em cima "
             "e marque tudo na tela do Google.")
ENABLE_API = "https://console.cloud.google.com/apis/library/youtubeanalytics.googleapis.com"


# ---------------- Ler os números ----------------

def _rows(answer: httpx.Response) -> list[dict]:
    if answer.status_code == 403:
        text = answer.text
        if "accessNotConfigured" in text or "has not been used" in text or "is disabled" in text:
            raise RuntimeError("Falta ligar a \"YouTube Analytics API\" no Google: abra o link \"Ligar a API\" aqui em cima, "
                               "clique em Ativar e depois em \"Ler os números agora\".")
        raise RuntimeError(RECONNECT)
    if answer.status_code == 401:
        raise RuntimeError(RECONNECT)
    if answer.status_code != 200:
        raise RuntimeError(f"O YouTube não entregou as estatísticas agora ({answer.status_code}). Tente mais tarde.")
    data = answer.json()
    names = [c["name"] for c in data.get("columnHeaders", [])]
    return [dict(zip(names, row)) for row in data.get("rows") or []]


def fetch(video_id: str, channel: str, client: httpx.Client | None = None) -> dict:
    """Totais, curva de retenção e de onde vieram as visualizações de um vídeo (3 consultas)."""
    with client or httpx.Client(timeout=30) as http:
        ask = lambda **params: _rows(youtube._send(http, channel, "GET", ANALYTICS, params={
            "ids": "channel==MINE", "startDate": "2020-01-01", "endDate": date.today().isoformat(),
            "filters": f"video=={video_id}", **params}))
        totals = (ask(metrics=TOTALS) or [{}])[0]
        curve = ask(metrics="audienceWatchRatio,relativeRetentionPerformance", dimensions="elapsedVideoTimeRatio",
                    sort="elapsedVideoTimeRatio")
        sources = ask(metrics="views", dimensions="insightTrafficSourceType", sort="-views")
        days = ask(metrics="views", dimensions="day", sort="day")
    return {"por_dia": {r["day"]: int(r["views"]) for r in days},
            "lido_em": time.time(), "totais": {k: v for k, v in totals.items() if v is not None},
            "retencao": [[round(float(r["elapsedVideoTimeRatio"]), 3), round(float(r["audienceWatchRatio"]), 4),
                          round(float(r.get("relativeRetentionPerformance") or 0), 3)] for r in curve],
            "origens": {r["insightTrafficSourceType"]: int(r["views"]) for r in sources}}


def before_after(video_id: str, channel: str, linked_at: str, client: httpx.Client | None = None) -> dict:
    """Views por dia do vídeo longo até 7 dias antes e até 7 dias depois de ligar o primeiro Short nele (#54).
    {} enquanto não há 2 dias de cada lado. O YouTube demora uns 2 dias para fechar os números: conta até o último dia que veio."""
    day = datetime.fromisoformat(linked_at).date()
    with client or httpx.Client(timeout=30) as http:
        rows = _rows(youtube._send(http, channel, "GET", ANALYTICS, params={
            "ids": "channel==MINE", "startDate": (day - timedelta(days=7)).isoformat(), "endDate": date.today().isoformat(),
            "filters": f"video=={video_id}", "metrics": "views", "dimensions": "day", "sort": "day"}))
    views = {date.fromisoformat(r["day"]): int(r["views"]) for r in rows}
    if not views:
        return {}
    first, last = min(views), min(max(views), day + timedelta(days=7))
    before, after = (day - first).days, (last - day).days  # o dia da ligação não conta para nenhum lado
    if before < 2 or after < 2:
        return {}
    total = lambda low, high: sum(n for d, n in views.items() if low <= d <= high)
    return {"antes": round(total(first, day - timedelta(days=1)) / before, 1),
            "depois": round(total(day + timedelta(days=1), last) / after, 1), "dias_antes": before, "dias_depois": after}


def read(folder: Path, channel: str, force: bool = False) -> dict:
    """Os números deste corte publicado, guardados na pasta dele. Lê de novo só se têm mais de 12 horas."""
    sent = youtube.sent(folder)
    if not sent:
        return {}
    path = folder / FILE
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    if old and not force and time.time() - old.get("lido_em", 0) < FRESH:
        return old
    found = fetch(sent["id"], channel)
    path.write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
    return found


# ---------------- Na mesma idade (#58) ----------------

AGES = (1, 3, 7)  # 24 h, 72 h e 7 dias
LATE = 2  # o YouTube leva uns 2 dias para fechar os números de um dia


CHECKS = 10  # menos views que isso antes da estreia é o dono conferindo o vídeo agendado, não público


def _born(by_day: dict[str, int], planned: str = "") -> str:
    """O primeiro dia com views de público. O YouTube manda também os dias zerados desde o começo da consulta (2020), antes
    de o vídeo existir. `planned`: a estreia agendada; as poucas views de antes dela não contam, mas se já eram muitas o
    vídeo saiu antes do combinado e vale o dia real. "" se ainda não estreou."""
    seen = {d: n for d, n in by_day.items() if n}
    if planned and sum(n for d, n in seen.items() if d < planned[:10]) < CHECKS:
        seen = {d: n for d, n in seen.items() if d >= planned[:10]}
    return min(seen, default="")


def at_age(by_day: dict[str, int], today: date | None = None, planned: str = "") -> dict[str, int]:
    """Views com 1, 3 e 7 dias de vida, contadas do primeiro dia com views. Só o que o YouTube já fechou: a idade que
    ainda não chegou (ou não fechou) fica de fora, nunca estimada."""
    born = _born(by_day, planned)
    if not born:
        return {}
    days = {date.fromisoformat(d): n for d, n in by_day.items()}
    first, closed = date.fromisoformat(born), (today or date.today()) - timedelta(days=LATE)
    return {f"{age}d": sum(n for d, n in days.items() if first <= d < first + timedelta(days=age))
            for age in AGES if first + timedelta(days=age - 1) <= closed}


SHORT_LENGTHS = ((30, "até 30 s"), (50, "30 a 50 s"), (75, "50 a 75 s"), (10 ** 6, "mais de 75 s"))
LONG_LENGTHS = ((300, "até 5 min"), (600, "5 a 10 min"), (1200, "10 a 20 min"), (10 ** 6, "mais de 20 min"))


def length_band(seconds: float, short: bool) -> str:
    return next(name for limit, name in (SHORT_LENGTHS if short else LONG_LENGTHS) if seconds <= limit)


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


def groups(videos: list[dict], short: bool, key: str, age: str = "3d") -> list[dict]:
    """Mediana de views na mesma idade, por jogo ou por faixa de duração. Só vídeos que já têm essa idade."""
    found: dict[str, list[dict]] = {}
    for video in videos:
        profile = video.get("perfil") or {}
        if video["short"] == short and age in profile.get("idade", {}) and profile.get(key):
            found.setdefault(profile[key], []).append(video)
    return sorted(({"nome": name, "videos": len(group), "mediana": round(_median([v["perfil"]["idade"][age] for v in group])),
                    "faixas": [v["perfil"]["faixa"] for v in group], "jogos": [v["perfil"]["jogo"] for v in group]}
                   for name, group in found.items()), key=lambda g: -g["mediana"])


def _mostly(values: list[str]) -> str:
    return max(set(values), key=values.count) if values else ""


def compare_lessons(videos: list[dict]) -> list[dict]:
    """Jogo e duração em 72 h. Só grupos com 3 vídeos ou mais. Se os jogos também diferem na duração, não dá para saber
    qual das duas fez a diferença, e a lição diz isso."""
    found = []
    for short, name in ((True, "Shorts"), (False, "vídeos longos")):
        for key, other, label in (("jogo_nome", "faixas", "jogo"), ("faixa", "jogos", "duração")):
            ready = [g for g in groups(videos, short, key) if g["videos"] >= MIN_VIDEOS]
            if len(ready) < 2:
                continue
            best, worst = ready[0], ready[-1]
            text = (f"Em 72 h, {name} {'de ' if key == 'jogo_nome' else 'com '}{best['nome']} têm mediana de {best['mediana']} "
                    f"views ({best['videos']} vídeos); {'de ' if key == 'jogo_nome' else 'com '}{worst['nome']}, "
                    f"{worst['mediana']} ({worst['videos']}).")
            mixed = _mostly(best[other]) != _mostly(worst[other])
            if mixed:
                text += (f" Mas os dois grupos também diferem na {'duração' if key == 'jogo_nome' else 'escolha do jogo'}: "
                         "não dá para saber qual das duas coisas fez a diferença.")
            elif worst["mediana"] and best["mediana"] < 1.3 * worst["mediana"]:
                text += " A diferença é pequena: por enquanto, tanto faz."
            found.append({"formato": name, "texto": text, "videos": best["videos"] + worst["videos"], "por": label,
                          "forca": 0 if mixed else round(1 - worst["mediana"] / max(1, best["mediana"]), 2)})
    return found


# ---------------- Testes do canal (#58) ----------------

TESTS = Path("data") / "testes.json"
TEST_SIZE = 4


def load_tests() -> list[dict]:
    try:
        return json.loads(TESTS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _save_tests(tests: list[dict]) -> None:
    TESTS.parent.mkdir(parents=True, exist_ok=True)
    TESTS.write_text(json.dumps(tests, ensure_ascii=False, indent=1), encoding="utf-8")


def new_test(question: str, short: bool, key: str, value: str, channel: str = "") -> dict:
    """Um teste: "DMC5 funciona no canal?" = os próximos Shorts com o jogo DMC5, contra os outros Shorts do canal."""
    if key not in ("jogo", "faixa") or not value.strip():
        raise ValueError("Escolha o que testar.")
    test = {"id": f"{int(time.time())}", "pergunta": " ".join(question.split())[:200] or f"{value} funciona no canal?",
            "short": short, "chave": key, "valor": value.strip(), "canal": channel, "desde": date.today().isoformat(),
            "fora": []}
    _save_tests(load_tests() + [test])
    return test


def drop_test(test_id: str) -> None:
    _save_tests([t for t in load_tests() if t["id"] != test_id])


def advice(test: dict) -> str:
    """O que fazer para o teste responder alguma coisa."""
    what = "Shorts" if test["short"] else "vídeos longos"
    keep = "a mesma faixa de duração" if test["chave"] == "jogo" else "o mesmo jogo"
    return (f"Faça {TEST_SIZE} {what} com {test['valor']}, um por dia, perto do horário de sempre, e mantenha {keep} dos outros. "
            f"O resultado sai quando os {TEST_SIZE} tiverem 3 dias de vida.")


def _match(video: dict, test: dict) -> bool:
    from .ai.who import _key
    profile = video.get("perfil") or {}
    if test["chave"] == "jogo":
        return _key(profile.get("jogo_nome", "")) == _key(test["valor"])
    return profile.get("faixa") == test["valor"]


def test_result(test: dict, videos: list[dict], age: str = "3d") -> dict:
    """Os vídeos do teste (publicados depois de começar e que batem com o que se testa) contra os outros do mesmo formato."""
    mine = [v for v in videos if v["short"] == test["short"] and (not test.get("canal") or v.get("canal", "") == test["canal"])]
    inside = [v for v in mine if _match(v, test) and (v.get("perfil") or {}).get("dia", "") >= test["desde"]
              and v["id"] not in test.get("fora", [])]
    others = [v for v in mine if not _match(v, test) and age in (v.get("perfil") or {}).get("idade", {})]
    ready = [v for v in inside if age in (v.get("perfil") or {}).get("idade", {})]
    result = {"videos": [{"id": v["id"], "titulo": v["titulo"], "url": v.get("url", ""), "pronto": v in ready} for v in inside],
              "faltam": max(0, TEST_SIZE - len(ready))}
    if len(ready) < TEST_SIZE or len(others) < MIN_VIDEOS:
        result["resposta"] = (f"Ainda não dá para saber: {len(ready)} de {TEST_SIZE} vídeos do teste com 3 dias"
                              + (f" e só {len(others)} outros para comparar." if len(others) < MIN_VIDEOS else "."))
        return result
    a, b = round(_median([v["perfil"]["idade"][age] for v in ready])), round(_median([v["perfil"]["idade"][age] for v in others]))
    result.update(teste=a, outros=b)
    if a >= 1.3 * b:
        result["resposta"] = f"Funciona: mediana de {a} views em 72 h, contra {b} dos outros."
    elif a <= 0.7 * b:
        result["resposta"] = f"Não funcionou: mediana de {a} views em 72 h, contra {b} dos outros."
    else:
        result["resposta"] = f"Ficou parecido: {a} views em 72 h, contra {b} dos outros. Não muda nada escolher isso."
    return result


# ---------------- O que estava na tela ----------------

def timeline(items: list[dict]) -> list[dict]:
    """Cada trecho no tempo do vídeo final: transições encavaladas e câmera lenta já contadas, como na exportação."""
    result, position = [], 0.0
    for index, item in enumerate(items):
        if index:
            choice = TRANSITIONS.get(item.get("transition", "corte"))
            position -= choice[1] if choice else 0.0
        item = {"impact": 0, "effect": "", **item}
        length = float(item["end"]) - float(item["start"]) + extra(item)
        at = moment(item)
        result.append({"indice": index, "de": round(max(0.0, position), 2), "ate": round(position + length, 2),
                       "tipo": item.get("kind", ""), "efeito": item.get("effect") if at is not None else "",
                       "impacto": round(position + moved(at, sections(item)), 2) if at is not None else None,
                       "cutscene": bool(item.get("cinematic")), "transicao": item.get("transition", "corte") if index else "",
                       "rotulo": str(item.get("chapter") or item.get("reason") or "")[:70]})
        position += length
    return result


# ---------------- Cruzar ----------------

def _watch(curve: list[list[float]], ratio: float) -> float:
    """Quantos ainda assistiam nesse ponto (interpolado entre os 100 pontos do YouTube)."""
    if not curve:
        return 0.0
    if ratio <= curve[0][0]:
        return curve[0][1]
    for (r1, w1, _), (r2, w2, _) in zip(curve, curve[1:]):
        if r1 <= ratio <= r2:
            return w1 + (w2 - w1) * (ratio - r1) / max(1e-6, r2 - r1)
    return curve[-1][1]


def features(segment: dict, short: bool) -> list[str]:
    """As marcas da edição de um trecho, para comparar entre vídeos."""
    found = []
    if segment["indice"] == 0:
        found.append("gancho (o 1º trecho)")
    if segment["tipo"] == "amostra":
        found.append("prévia do melhor momento no começo")
    if segment["cutscene"]:
        found.append("cutscene")
    found.append({"lenta": "câmera lenta", "zoom": "zoom no golpe"}.get(segment["efeito"], "sem efeito"))
    length = segment["ate"] - segment["de"]
    small, big = (6, 15) if short else (10, 40)
    found.append(f"trecho curto (até {small} s)" if length <= small else
                 f"trecho longo (mais de {big} s)" if length > big else "trecho médio")
    if segment["transicao"] and segment["transicao"] != "corte":
        found.append(f"entrou com transição {segment['transicao']}")
    return found


def analyze(performance: dict, items: list[dict], short: bool) -> dict:
    """O que a curva deste vídeo diz sobre cada trecho da edição."""
    curve, segments = performance.get("retencao") or [], timeline(items)
    totals = performance.get("totais") or {}
    if len(curve) < 10 or not segments:
        return {"pronto": False, "totais": totals, "origens": performance.get("origens") or {}}
    duration = segments[-1]["ate"]
    at = lambda seconds: _watch(curve, min(1.0, max(0.0, seconds / duration)))
    start, end = curve[0][1], curve[-1][1]
    average = max(1e-6, (start - end) / duration)  # o quanto o vídeo perde por segundo, em média
    rows = []
    for segment in segments:
        length = max(0.5, segment["ate"] - segment["de"])
        loss = (at(segment["de"]) - at(segment["ate"])) / length
        rows.append({**segment, "perda": round(loss / average, 2), "marcas": features(segment, short)})
    rewatched = []
    for (r1, w1, _), (r2, w2, _) in zip(curve, curve[1:]):
        if w2 - w1 >= 0.02:  # a curva subiu: gente voltou para rever
            moment_ = r2 * duration
            where = next((s for s in rows if s["de"] <= moment_ <= s["ate"]), rows[-1])
            near = where["impacto"] is not None and abs(where["impacto"] - moment_) <= 2.5
            rewatched.append({"em": round(moment_, 1), "trecho": where["indice"], "no_golpe": near, "efeito": where["efeito"]})
    hook = 3.0 if short else 30.0
    views, engaged = int(totals.get("views") or 0), int(totals.get("engagedViews") or 0)
    return {"pronto": True, "duracao": round(duration, 1), "totais": totals, "origens": performance.get("origens") or {},
            "inicio": round(at(hook), 3), "segundos_gancho": hook, "fim": round(end, 3),
            "aos_25": round(_watch(curve, 0.25), 3), "previa": segments[0]["tipo"] == "amostra",
            "comparada": round(sum(c[2] for c in curve) / len(curve), 3),
            "escolheram": round(min(1.0, engaged / views), 3) if short and views and engaged else None,
            "trechos": rows, "revistos": rewatched, "curva": [[round(c[0] * duration, 1), c[1]] for c in curve]}


def lessons(videos: list[dict]) -> list[dict]:
    """O que se repete em vários vídeos do mesmo formato. Cada lição traz em quantos vídeos apareceu."""
    found = []
    for short in (True, False):
        ready = [v for v in videos if v["short"] == short and v["analise"].get("pronto")]
        name = "Shorts" if short else "vídeos longos"
        if len(ready) < MIN_VIDEOS:
            if ready:
                found.append({"formato": name, "texto": f"Só {len(ready)} {name} com dados até agora: espere chegar a "
                                                        f"{MIN_VIDEOS} para as lições valerem.", "videos": len(ready), "forca": 0})
            continue
        by_mark: dict[str, list[float]] = {}
        for video in ready:
            seen: dict[str, list[float]] = {}
            for row in video["analise"]["trechos"]:
                for mark in row["marcas"]:
                    if mark.startswith("gancho"):  # o começo sempre perde mais (quem passa reto sai ali): não é lição
                        continue
                    seen.setdefault(mark, []).append(row["perda"])
            for mark, values in seen.items():  # cada vídeo vale um voto, por mais trechos que tenha
                by_mark.setdefault(mark, []).append(sum(values) / len(values))
        for mark, values in by_mark.items():
            if len(values) < MIN_VIDEOS:
                continue
            middle = sorted(values)[len(values) // 2]
            if middle <= 0.7:
                text = f"{mark.capitalize()}: o público sai {round((1 - middle) * 100)}% menos que no resto do vídeo."
            elif middle >= 1.4:
                text = f"{mark.capitalize()}: o público sai {round((middle - 1) * 100)}% mais que no resto do vídeo."
            else:
                continue
            found.append({"formato": name, "texto": text, "videos": len(values), "forca": round(abs(1 - middle), 2),
                          "marca": mark, "perda": round(middle, 2)})
        hits = [r for v in ready for r in v["analise"]["revistos"]]
        if len(hits) >= MIN_VIDEOS:
            on_blow = sum(r["no_golpe"] for r in hits)
            found.append({"formato": name, "texto": f"Dos {len(hits)} momentos que o público voltou para rever, {on_blow} "
                                                    "eram bem no golpe com efeito.", "videos": len({v["id"] for v in ready}),
                          "forca": round(on_blow / len(hits), 2)})
        chose = sorted(v["analise"]["escolheram"] for v in ready if v["analise"].get("escolheram") is not None)
        with_, without = ([v["analise"]["aos_25"] for v in ready if "aos_25" in v["analise"] and v["analise"]["previa"] == side]
                          for side in (True, False))
        if short and len(with_) >= MIN_VIDEOS and len(without) >= MIN_VIDEOS:  # #49: a prévia do golpe segura o público?
            a, b = (round(sorted(x)[len(x) // 2] * 100) for x in (with_, without))
            found.append({"formato": name, "texto": f"Aos 25% do Short, com a prévia do golpe no começo ficam {a}% do público; "
                                                    f"sem ela, {b}%.", "videos": len(with_) + len(without),
                          "forca": round(abs(a - b) / 100, 2)})
        if short and chose:  # a medida do YouTube para o gancho do Short: quem parou para assistir em vez de passar
            found.append({"formato": name, "texto": f"Nos Shorts, em média {round(chose[len(chose) // 2] * 100)}% escolheram "
                                                    "assistir em vez de passar direto.", "videos": len(chose), "forca": 0})
        elif not short:
            start = sorted(min(1.0, v["analise"]["inicio"]) for v in ready)[len(ready) // 2]
            found.append({"formato": name, "texto": f"Nos {name}, metade ainda tem {round(start * 100)}% do público aos "
                                                    f"{ready[0]['analise']['segundos_gancho']:g} s.", "videos": len(ready), "forca": 0})
    return sorted(found, key=lambda l: (l["formato"], -l["forca"]))


def profile(performance: dict, review: dict, items: list[dict], info: dict, same_day: int, card: dict | None = None,
            planned: str = "") -> dict:
    """O que muda de um vídeo para outro e pode explicar as views (#58). `card`: a ficha do corte (#65): versão do editor
    e opções que valeram; sem ela, versão "desconhecida". `planned`: a estreia agendada."""
    from .ai.who import _key
    short = review.get("aspect") == "9:16"
    line = timeline(items)
    seconds = line[-1]["ate"] if line else 0.0
    by_day = performance.get("por_dia") or {}
    game = " ".join(str(info.get("jogo") or "").split())
    return {"jogo": _key(game), "jogo_nome": game, "duracao": round(seconds, 1), "faixa": length_band(seconds, short),
            "modo": "estilo" if review.get("estilo") else "tutorial" if review.get("tutorial") else "história",
            "idioma": (review.get("publication") or {}).get("idioma", "pt"), "mesmo_dia": same_day,
            "dia": _born(by_day, planned), "idade": at_age(by_day, planned=planned), "ficha": card or {"versao": "desconhecida"}}


def gather(folders: list[Path], channel_of, load_review, kept_items, progress=lambda done, total, text: None,
           linked: dict[str, list[str]] | None = None, info_of=lambda folder: {}) -> dict:
    """`info_of`: o pedido de cada corte (jogo). `linked`: {id do vídeo longo: [quando cada Short foi ligado a ele]} (links.py).
    Lê os números de cada corte publicado, cruza com a edição e guarda tudo em data/aprendizado.json."""
    videos, problems = [], []
    for number, folder in enumerate(folders):
        sent = youtube.sent(folder) or {}
        progress(number, len(folders), sent.get("titulo", folder.name))
        try:
            performance = read(folder, channel_of(folder))
        except Exception as error:
            if str(error) in (RECONNECT,) or "Analytics API" in str(error):
                raise
            problems.append(f"{sent.get('titulo') or folder.name}: {error}")
            continue
        review = load_review(folder)
        short = review.get("aspect") == "9:16"
        bridge = {}
        if dates := sorted((linked or {}).get(sent.get("id"), [])):
            bridge = {"shorts": len(dates), "desde": dates[0][:10]}
            try:
                bridge.update(before_after(sent["id"], channel_of(folder), dates[0]))
            except Exception as error:
                problems.append(f"{sent.get('titulo') or folder.name} (antes e depois de ligar): {error}")
        info = info_of(folder)
        from . import ficha
        videos.append({"perfil": profile(performance, review, kept_items(review), info, 0, ficha.load(folder), sent.get("agendado") or ""), "ligacao": bridge, "id": sent.get("id"), "titulo": sent.get("titulo", ""), "url": sent.get("url", ""), "short": short,
                       "pasta": str(folder), "canal": channel_of(folder), "analise": analyze(performance, kept_items(review), short)})
    for video in videos:  # quantos do mesmo formato e canal saíram no mesmo dia (dividem o público)
        day = video["perfil"]["dia"]
        video["perfil"]["mesmo_dia"] = sum(1 for v in videos if day and v["perfil"]["dia"] == day and v["short"] == video["short"]
                                           and v["canal"] == video["canal"])
        names = [v["perfil"]["jogo_nome"] for v in videos if v["perfil"]["jogo"] == video["perfil"]["jogo"]]
        video["perfil"]["jogo_nome"] = _mostly(names)  # "Onimusha" e "ONIMUSHA" viram um nome só
    from . import goal
    goals = {}
    for key in dict.fromkeys(channel_of(folder) for folder in folders):  # cada canal vê só a própria meta
        try:
            numbers = goal.fetch(key)
            goals[key] = {**numbers, "perto": goal.closer([v for v in videos if v["canal"] == key])}
        except Exception as error:
            problems.append(f"meta do canal: {error}")
    data = {"lido_em": time.time(), "videos": videos, "licoes": lessons(videos) + compare_lessons(videos), "problemas": problems,
            "metas": goals}
    SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def load() -> dict:
    try:
        return json.loads(SUMMARY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# ---------------- Para a IA e para a tela ----------------

def _numbers(video: dict) -> dict:
    analysis = video["analise"]
    totals = analysis.get("totais") or {}
    return {"titulo": video.get("titulo", ""), "url": video.get("url", ""), "views": int(totals.get("views") or 0),
            "assistem": round(float(totals.get("averageViewPercentage") or 0)),
            "escolheram": round(analysis["escolheram"] * 100) if analysis.get("escolheram") is not None else None}


def summary(data: dict, channel: str = "") -> dict:
    """Por formato: os que foram melhor e pior (pelo quanto assistem, que não depende da idade do vídeo), as lições e
    quantos ainda esperam números. Só conta vídeo com views bastante para a porcentagem querer dizer algo."""
    found = {}
    videos = [v for v in data.get("videos", []) if not channel or v.get("canal", channel) == channel]
    for short, name in ((True, "Shorts"), (False, "vídeos longos")):
        mine = [_numbers(v) for v in videos if v["short"] == short]
        enough = sorted((m for m in mine if m["views"] >= (100 if short else 10)), key=lambda m: -m["assistem"])
        found[name] = {"melhores": enough[:3], "piores": enough[3:][-2:] if len(enough) >= 4 else [],
                       "licoes": [l["texto"] for l in data.get("licoes", []) if l["formato"] == name and l.get("videos", 0) >= MIN_VIDEOS],
                       "esperando": sum(1 for m in mine if not m["views"])}
    return found


def context(aspect: str, channel: str = "", data: dict | None = None) -> str:
    """O que o público já mostrou, em poucas linhas, para a IA montar o próximo vídeo sem repetir o que fez sair."""
    name = "Shorts" if aspect == "9:16" else "vídeos longos"
    part = summary(load() if data is None else data, channel)[name]
    if not part["melhores"]:
        return ""
    show = lambda items: " | ".join(
        f"\"{m['titulo']}\" ({m['views']} views, assistem {m['assistem']}%"
        + (f", {m['escolheram']}% escolheram assistir" if m["escolheram"] is not None else "") + ")" for m in items)
    lines = [f"O que o público deste canal mostrou nos {name} já publicados (números do YouTube; é pista, o pedido vence):",
             f"- Seguraram mais o público: {show(part['melhores'])}"]
    if part["piores"]:
        lines.append(f"- Seguraram menos: {show(part['piores'])}")
    lines += [f"- {text}" for text in part["licoes"]]
    from .goal import context as goal_line
    if line := goal_line(((load() if data is None else data).get("metas") or {}).get(channel)):
        lines.append(line)
    lines.append("- Use isso para escolher os trechos, a ordem, o gancho e o título: repita o tipo de momento que segurou o "
                 "público e evite o que fez sair. Não copie títulos.")
    return "\n".join(lines)
