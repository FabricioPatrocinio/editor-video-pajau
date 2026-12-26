"""Publicar no YouTube pela API oficial, com título, descrição e capa.

Cada pessoa cria uma vez a própria chave no Google (docs/YOUTUBE.md). A chave e os acessos ficam só no PC, em
data/youtube.json (fora do Git). Cada canal do Pajau tem a sua conta do YouTube, para um vídeo não cair no canal errado.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import secrets
import threading
import time
from datetime import datetime, time as clock, timedelta
from pathlib import Path

import httpx

from . import language
from .realtime import real_now

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3"
SCOPES = ("https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly "
          "https://www.googleapis.com/auth/yt-analytics.readonly")  # o último: estatísticas, para aprender com o canal
PLAYLISTS = "https://www.googleapis.com/auth/youtube"  # mexer em playlists: só é pedida a quem liga a opção (#54)
FILE = Path("data") / "youtube.json"
CHUNK = 8 * 1024 * 1024  # múltiplo de 256 KB, como a API pede
RETRIES, WAIT = 6, 2.0   # queda de internet no meio: espera 2, 4, 8… s e continua de onde parou
GAMING = "20"
VISIBILITY = {"publico": ("public", "🌎 Público assim que o HD ficar pronto"), "fila": ("public", "🗓️ Público no próximo horário livre"),
              "ja": ("public", "⚡ Público já (os primeiros veem embaçado)"),
              "nao_listado": ("unlisted", "🔗 Não listado"),
              "privado": ("private", "🔒 Privado")}
RELEASE = {"primeiro": "1º agora, os outros nos próximos horários", "fila": "todos nos próximos horários", "agora": "todos agora"}
# Almoço, fim da tarde e noite: só um ponto de partida. Quem sabe o horário do canal é o YouTube Studio dele.
OPTIONS = {"conta": "", "visibilidade": "publico", "sozinho": False, "playlist": False, "live": False, "lancamento": "primeiro", "horarios": ["12:00", "18:00", "21:00"]}
_PENDING: dict[str, tuple[str, str, str, str]] = {}  # state -> (code_verifier, canal do Pajau, voltar para, redirect)
_LOCK = threading.RLock()
_SENDING: set[str] = set()


# ---------------- O que fica guardado ----------------

def _load() -> dict:
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {"chave": data.get("chave") or {}, "contas": data.get("contas") or {}, "canais": data.get("canais") or {}}


def _save(data: dict) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    new = FILE.with_suffix(".novo")
    new.touch(mode=0o600)
    new.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    new.replace(FILE)


def save_key(text: str) -> None:
    """O arquivo JSON que o Google dá ao criar a chave."""
    try:
        data = json.loads(text)
    except ValueError:
        data = {}
    if isinstance(data, dict) and "web" in data:
        raise RuntimeError("Essa chave é do tipo \"Aplicativo da Web\". Crie outra do tipo \"App para computador\".")
    key = data.get("installed") if isinstance(data, dict) else None
    if not (isinstance(key, dict) and key.get("client_id") and key.get("client_secret")):
        raise RuntimeError("Esse não é o arquivo da chave. É o JSON que o Google oferece para baixar quando você cria a chave.")
    with _LOCK:
        _save({**_load(), "chave": {"id": str(key["client_id"]), "segredo": str(key["client_secret"])}})


def configured() -> bool:
    return bool(_load()["chave"])


def options(channel: str) -> dict:
    """Como publicar os vídeos deste canal do Pajau ("" = nenhum canal escolhido)."""
    return {**OPTIONS, **_load()["canais"].get(channel, {})}


def set_options(channel: str, **changes) -> dict:
    with _LOCK:
        data = _load()
        new = {**OPTIONS, **data["canais"].get(channel, {}), **changes}
        new["visibilidade"] = new["visibilidade"] if new["visibilidade"] in VISIBILITY else "publico"
        new["lancamento"] = new["lancamento"] if new["lancamento"] in RELEASE else "primeiro"
        new["horarios"] = new["horarios"] or OPTIONS["horarios"]
        data["canais"][channel] = new
        _save(data)
    return new


def account(channel: str) -> dict | None:
    """A conta do YouTube ligada a este canal do Pajau."""
    data = _load()
    found = data["contas"].get(options(channel)["conta"])
    return {"nome": found["nome"], "arroba": found.get("arroba", "")} if found and data["chave"] else None


def reads_stats(channel: str) -> bool:
    """A conta deste canal já deu a permissão de estatísticas? Contas conectadas antes dela precisam conectar de novo."""
    found = _load()["contas"].get(options(channel)["conta"]) or {}
    return "yt-analytics" in found.get("escopo", "")


def edits_playlists(channel: str) -> bool:
    """A conta já deu a permissão de playlists?"""
    found = _load()["contas"].get(options(channel)["conta"]) or {}
    return PLAYLISTS in found.get("escopo", "").split()


def edits_videos(channel: str) -> bool:
    """A conta já deu a permissão de editar vídeos (a mesma das playlists)? É ela que deixa pôr título e capa na live."""
    return edits_playlists(channel)


def publishes_alone(channel: str) -> bool:
    return bool(options(channel)["sozinho"] and account(channel))


def disconnect(channel: str) -> None:
    with _LOCK:
        key = options(channel)["conta"]
        set_options(channel, conta="", sozinho=False)
        data = _load()
        if not any(c.get("conta") == key for c in data["canais"].values()):
            data["contas"].pop(key, None)
            _save(data)


# ---------------- Login ----------------

def login_url(channel: str, back: str, redirect_uri: str) -> str:
    """Endereço do Google para a pessoa autorizar o Pajau a enviar vídeos para o canal dela."""
    key = _load()["chave"]
    if not key:
        raise RuntimeError("Falta a chave do YouTube.")
    verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(16)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    _PENDING[state] = (verifier, channel, back, redirect_uri)
    return str(httpx.URL(AUTH_URL, params={
        "client_id": key["id"], "redirect_uri": redirect_uri, "response_type": "code",
        "scope": f"{SCOPES} {PLAYLISTS}" if options(channel)["playlist"] or options(channel)["live"] else SCOPES,
        "access_type": "offline", "prompt": "consent select_account", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"}))


def login_back(state: str) -> str:
    return _PENDING[state][2] if state in _PENDING else "/"


def login_channel(state: str) -> str:
    """O canal do Pajau que pediu este login."""
    return _PENDING[state][1] if state in _PENDING else ""


def finish_login(code: str, state: str, handle: str = "", client: httpx.Client | None = None) -> dict:
    """Guarda o acesso. `handle`: o @ do canal do Pajau, que tem que ser o mesmo da conta escolhida no Google."""
    pending = _PENDING.pop(state, None)
    if not pending:
        raise RuntimeError("O login expirou. Clique em conectar de novo.")
    verifier, channel, _, redirect_uri = pending
    key = _load()["chave"]
    with client or httpx.Client(timeout=30) as http:
        answer = http.post(TOKEN_URL, data={"code": code, "client_id": key["id"], "client_secret": key["segredo"],
                                            "redirect_uri": redirect_uri, "grant_type": "authorization_code",
                                            "code_verifier": verifier})
        if answer.status_code != 200:
            raise RuntimeError("O Google não aceitou o login. Tente conectar de novo.")
        token = answer.json()
        if "youtube.upload" not in token.get("scope", SCOPES):
            raise RuntimeError("Faltou marcar a permissão de enviar vídeos na tela do Google. Conecte de novo e marque tudo.")
        mine = http.get(f"{API}/channels", params={"part": "snippet", "mine": "true"},
                        headers={"Authorization": f"Bearer {token['access_token']}"})
    if mine.status_code != 200:
        raise RuntimeError(f"O YouTube recusou: {_error(mine)}")
    items = mine.json().get("items") or []
    if not items:
        raise RuntimeError("Essa conta do Google não tem canal no YouTube. Escolha outra.")
    name, at = items[0]["snippet"]["title"], items[0]["snippet"].get("customUrl", "")
    if handle and at and handle.lower().lstrip("@") != at.lower().lstrip("@"):
        raise RuntimeError(f"Você entrou no canal {name} ({at}), mas este vídeo é do {handle}. Conecte de novo e escolha o certo.")
    with _LOCK:
        data = _load()
        data["contas"][items[0]["id"]] = {**data["contas"].get(items[0]["id"], {}), "nome": name, "arroba": at, "acesso": token["access_token"],
                                          "renovar": token.get("refresh_token", ""), "escopo": token.get("scope", ""),
                                          "vence": time.time() + int(token.get("expires_in", 3600)) - 60}
        _save(data)
        set_options(channel, conta=items[0]["id"])
    return {"nome": name, "arroba": at}


def _headers(http: httpx.Client, channel: str, force: bool = False) -> dict:
    """O acesso do canal. Renova quando chega a hora ou quando `force` (o Google recusou antes da hora)."""
    with _LOCK:
        data, key = _load(), options(channel)["conta"]
        found = data["contas"].get(key)
        if not found:
            raise RuntimeError("Este canal não está conectado ao YouTube.")
        if force or time.time() >= found["vence"]:
            answer = http.post(TOKEN_URL, data={"client_id": data["chave"]["id"], "client_secret": data["chave"]["segredo"],
                                                "refresh_token": found["renovar"], "grant_type": "refresh_token"})
            if answer.status_code in (400, 401):
                raise RuntimeError("O acesso ao YouTube venceu. Clique em \"sair\" e conecte de novo. Se isso acontece toda semana, "
                                   "falta clicar em \"Publicar app\" no Google (docs/YOUTUBE.md, passo 3).")
            if answer.status_code != 200:
                raise RuntimeError("O Google não respondeu agora. Tente de novo em alguns minutos.")
            fresh = answer.json()
            found.update(acesso=fresh["access_token"], vence=time.time() + int(fresh.get("expires_in", 3600)) - 60)
            _save(data)
        return {"Authorization": f"Bearer {found['acesso']}"}


def _send(http: httpx.Client, channel: str, method: str, url: str, headers: dict | None = None, **options) -> httpx.Response:
    """Um pedido ao Google com o acesso do canal. Se ele recusar o acesso (401), renova na hora e tenta de novo uma vez.
    Não dá para confiar só na hora guardada: com Windows e Linux no mesmo PC, o relógio pode subir horas adiantado e o
    Pajau acharia que o acesso ainda vale."""
    answer = http.request(method, url, headers={**_headers(http, channel), **(headers or {})}, **options)
    if answer.status_code == 401:
        answer = http.request(method, url, headers={**_headers(http, channel, force=True), **(headers or {})}, **options)
    return answer


# ---------------- Envio ----------------

def clean_text(text: str, limit: int) -> str:
    """O YouTube não aceita < e > no título e na descrição."""
    return (text or "").replace("<", "‹").replace(">", "›").strip()[:limit]


def _description(text: str, vertical: bool) -> str:
    if vertical and "#shorts" not in (text or "").lower():
        text = f"{text or ''}\n\n#Shorts"
    text = clean_text(text, 5000)
    while len(text.encode()) > 5000:  # o limite é em bytes: acento conta dois
        text = text[:-50]
    return text


def video_metadata(title: str, description: str, visibility: str, publish_at: str = "", vertical: bool = False,
                   tags: list[str] | None = None, choice: str = "pt", translation: dict | None = None) -> dict:
    """`choice`: o idioma da publicação (language.py). Só português não informa nada, como sempre foi. `translation`:
    {"idioma", "titulo", "descricao"}, que o YouTube mostra a quem usa aquele idioma."""
    description = _description(description, vertical)
    status = {"privacyStatus": VISIBILITY.get(visibility, VISIBILITY["privado"])[0], "selfDeclaredMadeForKids": False}
    if publish_at:  # agendado: o YouTube exige que fique privado até a hora, e ele mesmo põe no ar
        status.update(privacyStatus="private", publishAt=publish_at)
    snippet = {"title": " ".join(clean_text(title, 100).split()) or language.fallback_title(choice), "description": description,
               "categoryId": GAMING}
    if tags:
        snippet["tags"] = [t.lstrip("#") for t in tags][:15]
    if choice != "pt":
        snippet["defaultLanguage"] = language.CODES[language.main(choice)]
    result = {"snippet": snippet, "status": status}
    other = " ".join(clean_text((translation or {}).get("titulo", ""), 100).split())
    if choice != "pt" and other:
        result["localizations"] = {language.CODES[translation["idioma"]]: {
            "title": other, "description": _description(translation.get("descricao", ""), vertical)}}
    return result


def upload(video: Path, metadata: dict, channel: str, progress=lambda fraction, text: None,
           client: httpx.Client | None = None) -> str:
    """Envia em pedaços e devolve o id no YouTube. Se a internet cai, pergunta até onde chegou e continua dali: recomeçar do
    zero poderia publicar o mesmo vídeo duas vezes."""
    size = video.stat().st_size
    with client or httpx.Client(timeout=120) as http:
        start = _send(http, channel, "POST", f"{UPLOAD}/videos", params={"uploadType": "resumable", "part": ",".join(metadata)},
                      json=metadata, headers={"X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)})
        if start.status_code != 200:
            raise RuntimeError(f"O YouTube recusou o envio: {_error(start)}")
        place, sent, failures = start.headers["location"], 0, 0
        with video.open("rb") as data:
            while True:
                data.seek(sent)
                chunk = b"" if failures else data.read(CHUNK)
                span = f"bytes {sent}-{sent + len(chunk) - 1}/{size}" if chunk else f"bytes */{size}"
                try:
                    answer = _send(http, channel, "PUT", place, content=chunk, headers={"Content-Range": span})
                    broken = answer.status_code >= 500 or answer.status_code == 429
                except httpx.TransportError:
                    answer, broken = None, True
                if broken:
                    failures += 1
                    if failures > RETRIES:
                        raise RuntimeError("A internet caiu no meio do envio. Antes de enviar de novo, veja no YouTube Studio se o "
                                           "vídeo não chegou.")
                    time.sleep(WAIT * 2 ** (failures - 1))
                    continue
                failures = 0
                if answer.status_code in (200, 201):
                    return answer.json()["id"]
                if answer.status_code != 308:
                    raise RuntimeError(f"O envio parou: {_error(answer)}")
                received = answer.headers.get("range", "")
                sent = int(received.split("-")[-1]) + 1 if received else 0
                progress(sent / size, f"Enviando para o YouTube: {sent / size:.0%}")


def _small(image: Path) -> bytes:
    """O YouTube aceita capa de até 2 MB."""
    raw = image.read_bytes()
    if len(raw) <= 2_000_000:
        return raw
    from PIL import Image
    for quality in (85, 75, 60, 40):
        out = io.BytesIO()
        Image.open(image).convert("RGB").save(out, "JPEG", quality=quality)
        if out.tell() <= 2_000_000:
            break
    return out.getvalue()


def set_thumbnail(video_id: str, image: Path, channel: str, client: httpx.Client | None = None) -> str:
    """Põe a capa. Devolve um aviso se o YouTube não deixar."""
    try:
        with client or httpx.Client(timeout=60) as http:
            answer = _send(http, channel, "POST", f"{UPLOAD}/thumbnails/set", params={"videoId": video_id, "uploadType": "media"},
                           content=_small(image), headers={"Content-Type": "image/jpeg"})
    except (httpx.HTTPError, OSError, RuntimeError) as error:
        return f"O vídeo foi enviado, mas a capa não: {error}"
    if answer.status_code == 200:
        return ""
    return (f"O vídeo foi enviado, mas o YouTube não aceitou a capa ({_error(answer)}). Costuma ser canal ainda não "
            "verificado por telefone: youtube.com/verify.")


def current_live(channel: str, client: httpx.Client | None = None) -> dict | None:
    """A transmissão no ar agora (ou a próxima agendada): {"id", "titulo", "estado"}. None se não houver."""
    with client or httpx.Client(timeout=30) as http:
        for status in ("active", "upcoming"):
            answer = _send(http, channel, "GET", f"{API}/liveBroadcasts",
                           params={"part": "snippet,status", "broadcastStatus": status, "broadcastType": "all", "maxResults": 5})
            if answer.status_code != 200:
                raise RuntimeError(f"O YouTube não mostrou as lives: {_error(answer)}")
            items = answer.json().get("items") or []
            if items:
                item = sorted(items, key=lambda i: i["snippet"].get("actualStartTime") or i["snippet"].get("scheduledStartTime") or "")[-1]
                return {"id": item["id"], "titulo": item["snippet"].get("title", ""), "estado": status}
    return None


def create_live(title: str, description: str, channel: str, client: httpx.Client | None = None,
                privacy: str = "public") -> str:
    """Cria a transmissão no canal e liga na chave do OBS (a padrão), com início e fim automáticos: quando o OBS
    começa a enviar, a live entra no ar sozinha, sem abrir o YouTube Studio. Devolve o id (o mesmo do vídeo)."""
    if not edits_videos(channel):
        raise RuntimeError("Falta a permissão de editar vídeos: ligue \"Pôr título e capa na live\" e conecte o YouTube de novo.")
    from datetime import datetime, timezone
    with client or httpx.Client(timeout=30) as http:
        answer = _send(http, channel, "GET", f"{API}/liveStreams", params={"part": "snippet,cdn", "mine": "true", "maxResults": 50})
        streams = answer.json().get("items") or [] if answer.status_code == 200 else []
        if not streams:
            raise RuntimeError(f"O YouTube não mostrou a chave de transmissão do canal: {_error(answer)}")
        stream = next((s for s in streams if s["snippet"].get("isDefaultStream")), streams[0])
        body = {"snippet": {"title": clean_text(title, 100), "description": clean_text(description, 5000),
                            "scheduledStartTime": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
                "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
                "contentDetails": {"enableAutoStart": True, "enableAutoStop": True, "enableDvr": True}}
        answer = _send(http, channel, "POST", f"{API}/liveBroadcasts", params={"part": "snippet,status,contentDetails"},
                       json=body)
        if answer.status_code not in (200, 201):
            raise RuntimeError(f"O YouTube não criou a live: {_error(answer)}")
        broadcast = answer.json()["id"]
        answer = _send(http, channel, "POST", f"{API}/liveBroadcasts/bind",
                       params={"id": broadcast, "part": "id,contentDetails", "streamId": stream["id"]})
        if answer.status_code != 200:
            raise RuntimeError(f"O YouTube criou a live mas não ligou na chave do OBS: {_error(answer)}")
    return broadcast


def update_video(video_id: str, title: str, description: str, channel: str, client: httpx.Client | None = None,
                 tags: list[str] | None = None) -> None:
    """Troca título e descrição de um vídeo (ou live) que já está no canal, mantendo categoria e o resto."""
    if not edits_videos(channel):
        raise RuntimeError("Falta a permissão de editar vídeos: ligue \"Pôr título e capa na live\" e conecte o YouTube de novo.")
    with client or httpx.Client(timeout=30) as http:
        answer = _send(http, channel, "GET", f"{API}/videos", params={"part": "snippet", "id": video_id})
        items = answer.json().get("items") or [] if answer.status_code == 200 else []
        if not items:
            raise RuntimeError(f"O YouTube não achou o vídeo {video_id}.")
        old = items[0]["snippet"]
        snippet = {"title": clean_text(title, 100), "description": clean_text(description, 5000),
                   "categoryId": old.get("categoryId") or GAMING, "tags": tags if tags is not None else old.get("tags", [])}
        for key in ("defaultLanguage", "defaultAudioLanguage"):
            if old.get(key):
                snippet[key] = old[key]
        answer = _send(http, channel, "PUT", f"{API}/videos", params={"part": "snippet"},
                       json={"id": video_id, "snippet": snippet})
        if answer.status_code != 200:
            raise RuntimeError(f"O YouTube não aceitou o título novo: {_error(answer)}")


def processed(video_id: str, channel: str, client: httpx.Client | None = None) -> bool:
    """O YouTube já terminou de processar? Antes disso ele não aceita capa de Short."""
    with client or httpx.Client(timeout=30) as http:
        answer = _send(http, channel, "GET", f"{API}/videos", params={"part": "status", "id": video_id})
    items = answer.json().get("items") or [] if answer.status_code == 200 else []
    return bool(items) and items[0]["status"].get("uploadStatus") == "processed"


def _error(answer: httpx.Response) -> str:
    try:
        error = answer.json()["error"]
        message = str(error["message"])
        reason = str((error.get("errors") or [{}])[0].get("reason", ""))
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        message, reason = answer.text[:200], ""
    if reason == "uploadLimitExceeded":
        return "o seu canal chegou ao limite de vídeos por dia. Tente amanhã."
    if "quota" in (reason + message).lower():
        return "o limite diário da sua chave acabou. Tente amanhã."
    if reason == "accessNotConfigured":
        return "falta ativar a \"YouTube Data API v3\" no Google (docs/YOUTUBE.md, passo 2)."
    return message


def _seconds(iso: str) -> int:
    h, m, s = (re.search(rf"(\d+){unit}", iso or "") for unit in "HMS")
    return sum(int(x.group(1)) * k for x, k in ((h, 3600), (m, 60), (s, 1)) if x)


def _when(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone()


def _channel_videos(channel: str, client: httpx.Client | None = None) -> list[dict]:
    """Os 50 últimos envios do canal conectado, inclusive os agendados (3 unidades da cota)."""
    with client or httpx.Client(timeout=30) as http:
        get = lambda path, **params: _send(http, channel, "GET", f"{API}/{path}", params=params).raise_for_status().json()
        mine = get("channels", part="contentDetails", mine="true")["items"][0]
        uploads = mine["contentDetails"]["relatedPlaylists"]["uploads"]
        ids = [i["contentDetails"]["videoId"] for i in get("playlistItems", part="contentDetails", playlistId=uploads,
                                                            maxResults=50).get("items", [])]
        return get("videos", part="snippet,statistics,contentDetails,status", id=",".join(ids)).get("items", []) if ids else []


def public_stats(ids: list[str], channel: str, client: httpx.Client | None = None) -> dict[str, dict]:
    """Views e duração de vídeos públicos de qualquer canal, 50 por consulta (a leitura sem login não traz as views dos
    Shorts). Precisa de uma conta conectada, só para ler."""
    found: dict[str, dict] = {}
    with client or httpx.Client(timeout=30) as http:
        for start in range(0, len(ids), 50):
            answer = _send(http, channel, "GET", f"{API}/videos", params={
                "part": "statistics,contentDetails", "id": ",".join(ids[start:start + 50]), "maxResults": 50})
            if answer.status_code != 200:
                raise RuntimeError(_error(answer))
            for item in answer.json().get("items", []):
                found[item["id"]] = {"views": int(item.get("statistics", {}).get("viewCount", 0)),
                                     "segundos": _seconds(item.get("contentDetails", {}).get("duration", ""))}
    return found


def channel_stats(channel: str, client: httpx.Client | None = None) -> list[dict]:
    """Os vídeos públicos do canal com views, likes, comentários, views por dia e a hora em que saíram."""
    now, found = real_now(), []
    for item in _channel_videos(channel, client):
        if (item.get("status") or {}).get("privacyStatus", "public") != "public":
            continue
        numbers, born = item.get("statistics", {}), _when(item["snippet"]["publishedAt"])
        views, days = int(numbers.get("viewCount", 0)), max(1.0, (now - born).total_seconds() / 86400)
        found.append({"titulo": item["snippet"]["title"][:120], "views": views, "likes": int(numbers.get("likeCount", 0)),
                      "comentarios": int(numbers.get("commentCount", 0)), "por_dia": round(views / days, 1),
                      "dias": int(days), "hora": born.hour, "segundos": _seconds(item.get("contentDetails", {}).get("duration", ""))})
    return found


# ---------------- Ritmo do canal ----------------
# Dois vídeos do mesmo formato muito perto disputam o mesmo público e o mesmo espaço no feed. Short e vídeo longo
# vivem em prateleiras diferentes do YouTube, então cada formato tem o seu ritmo.
PACE = {True: (timedelta(hours=3), 3), False: (timedelta(hours=20), 1)}  # Short / longo: espaço mínimo e máximo por dia
APART = timedelta(hours=1)  # entre um Short e um longo
_AGENDA: dict[str, tuple[float, list]] = {}


def agenda_from(items: list[dict], now: datetime | None = None) -> list[tuple[datetime, bool]]:
    """Quando cada vídeo do canal foi (ou vai) ao ar e se é Short. Privado sem data e não listado não ocupam o feed."""
    now, found = now or real_now(), []
    for item in items:
        status = item.get("status") or {}
        if status.get("publishAt") and _when(status["publishAt"]) > now:
            when = _when(status["publishAt"])
        elif status.get("privacyStatus", "public") == "public":
            when = _when(item["snippet"]["publishedAt"])
        else:
            continue
        found.append((when, 0 < _seconds((item.get("contentDetails") or {}).get("duration", "")) <= 180))
    return found


def channel_agenda(channel: str, client: httpx.Client | None = None) -> list[tuple[datetime, bool]]:
    """A agenda de verdade do canal (inclusive o que foi agendado direto no Studio), lida no máximo a cada 10 minutos. Sem internet: vazia."""
    cached = _AGENDA.get(channel)
    if cached and time.time() - cached[0] < 600:
        return cached[1]
    try:
        # Só escolhe o tempo limite (internet lenta não pode travar a tela). Quem abre e fecha o cliente é
        # _channel_videos: abrir aqui também dava "Cannot open a client instance more than once".
        found = agenda_from(_channel_videos(channel, client or httpx.Client(timeout=8))) if account(channel) else []
    except Exception as error:
        from .log import problem
        problem("youtube.agenda", error)
        found = cached[1] if cached else []
        _AGENDA[channel] = (time.time() - 540, found)  # sem resposta: tenta de novo daqui a 1 minuto, não a cada clique
        return found
    _AGENDA[channel] = (time.time(), found)
    return found


def _busy(channel: str) -> list[tuple[datetime, bool | None]]:
    """O que o canal já tem no ar ou marcado: o que o YouTube diz e o que o Pajau marcou (ainda pode não aparecer lá)."""
    local = []
    for entry in (_load()["contas"].get(options(channel)["conta"]) or {}).get("agenda", []):
        when, _, kind = entry.partition("|")
        local.append((datetime.fromisoformat(when), {"s": True, "l": False}.get(kind)))
    return channel_agenda(channel) + local


def _clash(slot: datetime, short: bool, busy: list) -> tuple[datetime, bool | None] | None:
    """O vídeo do canal que fica perto demais deste horário, ou None se o horário está livre."""
    gap, per_day = PACE[short]
    same_day = [t for t, kind in busy if kind == short and t.astimezone().date() == slot.date()]
    near = lambda kinds, room: [(w, k) for w, k in busy if k in kinds and abs(w - slot) < room]
    found = near((short,), gap) or ([(max(same_day), short)] if len(same_day) >= per_day else []) or \
        near((not short, None), APART)  # o mesmo formato explica melhor o porquê
    return min(found, key=lambda b: abs(b[0] - slot)) if found else None


def next_free(channel: str, short: bool = False, now: datetime | None = None,
              wait: timedelta = timedelta(minutes=20)) -> str:
    """O próximo horário do canal com espaço para mais um vídeo deste formato."""
    now, busy = now or real_now(), _busy(channel)
    for day in range(90):
        date = (now + timedelta(days=day)).date()
        for hour in options(channel)["horarios"]:
            slot = datetime.combine(date, clock.fromisoformat(hour)).astimezone()
            if slot >= now + wait and not _clash(slot, short, busy):
                return slot.isoformat(timespec="seconds")
    raise RuntimeError("A agenda deste canal está cheia pelos próximos 90 dias.")


def best_moment(channel: str, short: bool, wait: timedelta, now: datetime | None = None) -> tuple[str, str]:
    """Para "público assim que o HD ficar pronto": já, se o canal tem espaço; senão o próximo horário livre, e o porquê."""
    now = now or real_now()
    soon, busy = now + wait, _busy(channel)
    clash = _clash(soon, short, busy)
    if not clash:
        return soon.isoformat(timespec="seconds"), ""
    when, kind = clash
    what = "um Short" if kind else "um vídeo longo" if kind is False else "um vídeo"
    told = f"{'saiu' if when <= now else 'vai sair'} {what} {_ago(when, now)}"
    return next_free(channel, short, now, wait), f"No canal {told}: este ficou para o próximo horário livre, para um não roubar o público do outro."


def _ago(when: datetime, now: datetime) -> str:
    hours = abs(when - now).total_seconds() / 3600
    span = f"{round(hours * 60)} min" if hours < 1 else f"{hours:.0f} h"
    return f"há {span}" if when <= now else f"daqui a {span}"


def best_hours(stats: list[dict], short: bool) -> list[str]:
    """Os horários em que os vídeos deste formato mais pegaram (views por dia). Só com 10 vídeos ou mais: menos que isso é sorte."""
    mine = [p for p in stats if "hora" in p and (0 < p["segundos"] <= 180) == short]
    if len(mine) < 10:
        return []
    by_hour: dict[int, list[float]] = {}
    for post in mine:
        by_hour.setdefault(post["hora"], []).append(post["por_dia"])
    middle = lambda values: sorted(values)[len(values) // 2]
    ranked = sorted((h for h, v in by_hour.items() if len(v) >= 2), key=lambda h: -middle(by_hour[h]))
    return [f"{h:02d}:00" for h in sorted(ranked[:3])]


# ---------------- Playlist do jogo ----------------

def _remember_playlist(channel: str, game: str, playlist: str) -> None:
    with _LOCK:
        data = _load()
        found = data["contas"].get(options(channel)["conta"])
        if found:
            found.setdefault("playlists", {})[game] = playlist
            _save(data)


def _find_playlist(http: httpx.Client, channel: str, game: str, key: str) -> str:
    """A playlist com o nome do jogo no canal; se não existe, cria (pública)."""
    from .ai.who import _key
    page = ""
    while True:
        answer = _send(http, channel, "GET", f"{API}/playlists", params={
            "part": "snippet", "mine": "true", "maxResults": 50, **({"pageToken": page} if page else {})})
        if answer.status_code != 200:
            raise RuntimeError(_error(answer))
        data = answer.json()
        for item in data.get("items", []):
            if _key(item["snippet"]["title"]) == key:
                return item["id"]
        page = data.get("nextPageToken", "")
        if not page:
            break
    answer = _send(http, channel, "POST", f"{API}/playlists", params={"part": "snippet,status"}, json={
        "snippet": {"title": clean_text(game, 150)}, "status": {"privacyStatus": "public"}})
    if answer.status_code != 200:
        raise RuntimeError(_error(answer))
    return answer.json()["id"]


def add_to_playlist(video_id: str, game: str, channel: str, client: httpx.Client | None = None) -> None:
    """Põe o vídeo na playlist do jogo. A playlist fica guardada; se a pessoa apagou, procura ou cria de novo."""
    from .ai.who import _key
    key = _key(game)
    if not key:
        raise RuntimeError("Sem o nome do jogo não sei em qual playlist pôr.")
    account_data = _load()["contas"].get(options(channel)["conta"]) or {}
    known = (account_data.get("playlists") or {}).get(key, "")
    with client or httpx.Client(timeout=30) as http:
        for attempt in (known, ""):
            playlist = attempt or _find_playlist(http, channel, game, key)
            answer = _send(http, channel, "POST", f"{API}/playlistItems", params={"part": "snippet"}, json={
                "snippet": {"playlistId": playlist, "resourceId": {"kind": "youtube#video", "videoId": video_id}}})
            if answer.status_code == 200:
                _remember_playlist(channel, key, playlist)
                return
            if not (attempt and answer.status_code == 404):
                raise RuntimeError(_error(answer))


# ---------------- Um corte do Pajau ----------------

def read_result(folder: Path) -> dict:
    try:
        return json.loads((folder / "resultado.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def record(folder: Path, **changes) -> None:
    with _LOCK:
        result = read_result(folder)
        result["youtube"] = {**(result.get("youtube") or {}), **changes}
        (folder / "resultado.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


def sent(folder: Path) -> dict | None:
    found = read_result(folder).get("youtube") or {}
    return found if found.get("id") else None


def read_hours(text: str) -> list[str]:
    """"12h, 18:30 e 21" vira ["12:00", "18:30", "21:00"]."""
    found = {(int(h), int(m or 0)) for h, m in re.findall(r"\b(\d{1,2})(?:\s*[:hH]\s*(\d{2})?)?(?!\d)", text or "")}
    return [f"{h:02d}:{m:02d}" for h, m in sorted(found) if h < 24 and m < 60][:8]


def hd_wait(video: Path, vertical: bool) -> timedelta:
    """O YouTube libera primeiro em 360p e só depois em HD. Este é o tempo, com folga, para o vídeo já estrear nítido."""
    from .download.youtube import probe_video
    try:
        minutes = float(probe_video(video)["duration"]) / 60
    except Exception:
        minutes = 1 if vertical else 10
    return timedelta(minutes=20 if vertical else min(180, round(30 + 4 * minutes)))


def _book(channel: str, when: str, short: bool | None = None, keep: bool = True) -> None:
    """Marca (ou desmarca, se o envio falhou) um horário na agenda da conta. "|s" = Short, "|l" = longo."""
    entry = when + {True: "|s", False: "|l"}.get(short, "")
    with _LOCK:
        data = _load()
        found = data["contas"].get(options(channel)["conta"])
        if found:
            old = (real_now() - timedelta(days=2)).isoformat()
            found["agenda"] = [t for t in found.get("agenda", []) if t != entry and t[:10] >= old[:10]] + [entry] * keep
            _save(data)
        _AGENDA.pop(channel, None)


def publish(folder: Path, channel: str, title: str, description: str, vertical: bool, tags: list[str], cover: Path | None,
            visibility: str = "", publish_at: str = "", progress=lambda fraction, text: None, pace: bool = True,
            choice: str = "pt", translation: dict | None = None, by_hand: bool = False) -> dict:
    """Envia o vídeo pronto desta pasta e anota o que foi enviado. pace=False: a pessoa pediu "todos agora".
    Short só sai sem clique (by_hand=False) se o jurado (ai/jury.py) não reprovou: vale também para quem chama daqui."""
    from .ai import jury
    from .export.soundtrack import with_credit
    description = with_credit(description, read_result(folder))
    if vertical and not by_hand:
        jury.require(folder, read_result(folder).get("video", ""), title)
    key = str(folder.resolve())
    with _LOCK:
        if key in _SENDING:
            raise RuntimeError("Este vídeo já está sendo enviado.")
        _SENDING.add(key)
    try:
        visibility = visibility or options(channel)["visibilidade"]
        wait, hd, why = hd_wait(Path(read_result(folder)["video"]), vertical), visibility == "publico" and not publish_at, ""
        if visibility == "fila":
            visibility, publish_at = "publico", next_free(channel, vertical, wait=wait)
        elif hd:
            publish_at, why = best_moment(channel, vertical, wait) if pace else \
                ((real_now() + wait).isoformat(timespec="seconds"), "")
            hd = not why
        when = publish_at or real_now().isoformat(timespec="seconds")
        if visibility in ("publico", "ja"):
            _book(channel, when, vertical)
        record(folder, titulo=title, descricao=description, **({"traducao": translation} if translation else {}))  # se falhar, o que a pessoa escreveu continua na tela
        meta = video_metadata(title, description, visibility, publish_at, vertical, tags, choice, translation)
        owner = account(channel) or {}
        try:
            video_id = upload(Path(read_result(folder)["video"]), meta, channel, progress)
        except Exception:
            _book(channel, when, vertical, keep=False)
            raise
        record(folder, id=video_id, url=f"https://youtu.be/{video_id}", studio=f"https://studio.youtube.com/video/{video_id}/edit",
                visibilidade=visibility, agendado=publish_at, hd=hd, motivo=why, conta=owner.get("nome", ""), erro="",
                ligacao={},  # vídeo novo no YouTube: a ligação do Short (links.py) começa de novo
                capa="esperando" if cover else "")
        if cover and vertical:  # a capa do Short só entra depois que o YouTube processa: espera por fora
            threading.Thread(target=_cover_later, args=(folder, video_id, cover, channel), daemon=True).start()
        elif cover:
            progress(0.99, "Enviando a capa…")
            record(folder, capa=set_thumbnail(video_id, cover, channel) or "ok")
        return sent(folder) or {}
    finally:
        with _LOCK:
            _SENDING.discard(key)


def _cover_later(folder: Path, video_id: str, cover: Path, channel: str, tries: int = 60, pause: float = 20) -> None:
    for _ in range(tries):
        try:
            if processed(video_id, channel):
                break
        except (httpx.HTTPError, RuntimeError, ValueError):
            pass
        time.sleep(pause)
    if folder.exists():
        record(folder, capa=set_thumbnail(video_id, cover, channel) or "ok")


def note_failure(folder: Path, error: Exception) -> None:
    """Falhou sozinho: o vídeo continua pronto no PC e a tela mostra o motivo, com o botão para tentar de novo."""
    record(folder, erro=str(error) or error.__class__.__name__)
    from .log import problem
    problem("youtube.publicar sozinho", error, pasta=folder.name)
