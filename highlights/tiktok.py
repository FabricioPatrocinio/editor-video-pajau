"""Mandar o Short para a caixa de entrada do TikTok, como rascunho.

O TikTok não deixa um app sem aprovação postar público, então o Pajau entrega o vídeo pronto na caixa de entrada e a
pessoa posta pelo app (onde também pode pôr uma música do TikTok). A API não aceita legenda no rascunho: a tela do Pajau
mostra a legenda pronta para copiar. Chave e acesso ficam só no PC, em data/tiktok.json (fora do Git). docs/TIKTOK.md.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from pathlib import Path

import httpx

from . import youtube

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
API = "https://open.tiktokapis.com/v2"
SCOPES = "user.info.basic,video.upload"
FILE = Path("data") / "tiktok.json"
CHUNK = 10 * 1024 * 1024  # o TikTok pede pedaços de 5 a 64 MB; o último pode ser maior
RETRIES, WAIT = 4, 2.0
CAPTION = 2200
_PENDING: dict[str, tuple[str, str, str]] = {}  # state -> (code_verifier, voltar para, redirect)

PROBLEMS = {
    "spam_risk_too_many_pending_share": "O TikTok aceita no máximo 5 rascunhos esperando por dia. Poste ou apague os que "
                                        "estão na caixa de entrada do app e tente de novo amanhã.",
    "spam_risk_user_banned_from_posting": "O TikTok bloqueou novos envios desta conta por enquanto.",
    "scope_not_authorized": "Faltou a permissão de enviar vídeo. Clique em \"sair\", conecte de novo e aceite tudo "
                            "(e confira se o app tem o Content Posting API, docs/TIKTOK.md).",
    "access_token_invalid": "O acesso ao TikTok venceu. Clique em \"sair\" e conecte de novo.",
    "rate_limit_exceeded": "O TikTok pediu para esperar um minuto. Tente de novo daqui a pouco.",
    "duration_check_failed": "O TikTok recusou a duração do vídeo (a sua conta pode ter limite de 3, 5 ou 10 minutos).",
    "file_format_check_failed": "O TikTok não aceitou o formato do arquivo.",
    "frame_rate_check_failed": "O TikTok não aceitou a taxa de quadros do vídeo.",
    "picture_size_check_failed": "O TikTok não aceitou o tamanho da imagem do vídeo.",
}


# ---------------- O que fica guardado ----------------

def _load() -> dict:
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {"chave": data.get("chave") or {}, "conta": data.get("conta") or {}}


def _save(data: dict) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    new = FILE.with_suffix(".novo")
    new.touch(mode=0o600)
    new.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    new.replace(FILE)


def save_key(key: str, secret: str) -> None:
    """O Client key e o Client secret da página do app no TikTok for Developers."""
    key, secret = (key or "").strip(), (secret or "").strip()
    if len(key) < 8 or len(secret) < 8 or " " in key + secret:
        raise RuntimeError("Copie o Client key e o Client secret da página do seu app no TikTok for Developers.")
    with youtube._LOCK:
        _save({**_load(), "chave": {"id": key, "segredo": secret}})


def configured() -> bool:
    return bool(_load()["chave"])


def account() -> dict | None:
    found = _load()["conta"]
    return {"nome": found.get("nome", "")} if found.get("renovar") else None


def disconnect() -> None:
    with youtube._LOCK:
        _save({**_load(), "conta": {}})


# ---------------- Login ----------------

def login_url(back: str, redirect_uri: str) -> str:
    """Endereço do TikTok para a pessoa autorizar. No desktop o TikTok quer o desafio em hexadecimal."""
    key = _load()["chave"]
    if not key:
        raise RuntimeError("Falta a chave do TikTok.")
    verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(16)
    _PENDING[state] = (verifier, back, redirect_uri)
    return str(httpx.URL(AUTH_URL, params={
        "client_key": key["id"], "scope": SCOPES, "redirect_uri": redirect_uri, "response_type": "code", "state": state,
        "code_challenge": hashlib.sha256(verifier.encode()).hexdigest(), "code_challenge_method": "S256"}))


def login_back(state: str) -> str:
    return _PENDING[state][1] if state in _PENDING else "/"


def _keep(found: dict, token: dict) -> None:
    now = time.time()
    found.update(acesso=token["access_token"], vence=now + int(token.get("expires_in", 7200)) - 60,
                 renovar=token["refresh_token"], renovar_vence=now + int(token.get("refresh_expires_in", 0)))


def finish_login(code: str, state: str, client: httpx.Client | None = None) -> dict:
    pending = _PENDING.pop(state, None)
    if not pending:
        raise RuntimeError("O login expirou. Clique em conectar de novo.")
    verifier, _, redirect_uri = pending
    key = _load()["chave"]
    with client or httpx.Client(timeout=30) as http:
        answer = http.post(TOKEN_URL, data={"client_key": key["id"], "client_secret": key["segredo"], "code": code,
                                            "grant_type": "authorization_code", "redirect_uri": redirect_uri,
                                            "code_verifier": verifier})
        token = answer.json() if answer.status_code == 200 else {}
        if not token.get("access_token"):
            raise RuntimeError("O TikTok não aceitou o login. Confira o Client key, o Client secret e o endereço de volta "
                               "(docs/TIKTOK.md) e conecte de novo.")
        if "video.upload" not in token.get("scope", ""):
            raise RuntimeError("Faltou aceitar a permissão de enviar vídeo na tela do TikTok. Conecte de novo e aceite tudo.")
        me = http.get(f"{API}/user/info/", params={"fields": "open_id,display_name"},
                      headers={"Authorization": f"Bearer {token['access_token']}"})
    user = ((me.json().get("data") or {}).get("user") or {}) if me.status_code == 200 else {}
    found = {"nome": user.get("display_name") or "sua conta", "open_id": token.get("open_id", "")}
    _keep(found, token)
    with youtube._LOCK:
        _save({**_load(), "conta": found})
    return {"nome": found["nome"]}


def _headers(http: httpx.Client) -> dict:
    with youtube._LOCK:
        data = _load()
        found, key = data["conta"], data["chave"]
        if not found.get("renovar"):
            raise RuntimeError("Conecte o TikTok primeiro.")
        if time.time() >= found["vence"]:
            answer = http.post(TOKEN_URL, data={"client_key": key["id"], "client_secret": key["segredo"],
                                                "grant_type": "refresh_token", "refresh_token": found["renovar"]})
            token = answer.json() if answer.status_code == 200 else {}
            if not token.get("access_token"):
                raise RuntimeError(PROBLEMS["access_token_invalid"])
            _keep(found, token)  # o TikTok troca o refresh token a cada renovação: guarda o novo
            _save(data)
        return {"Authorization": f"Bearer {found['acesso']}"}


# ---------------- Envio ----------------

def chunks(size: int) -> tuple[int, int]:
    """(tamanho do pedaço, quantos). Até 5 MB vai inteiro; o resto da divisão vai no último pedaço."""
    if size < 5 * 1024 * 1024:
        return size, 1
    return CHUNK, max(1, size // CHUNK)


def _problem(answer: httpx.Response) -> str:
    try:
        code = str(answer.json()["error"]["code"])
    except (ValueError, KeyError, TypeError):
        code = ""
    return PROBLEMS.get(code) or f"O TikTok recusou ({code or answer.status_code})."


def caption(title: str, hashtags: list[str]) -> str:
    """O texto para colar no TikTok: o título e as hashtags (sem a #shorts, que é do YouTube)."""
    tags = [t if t.startswith("#") else f"#{t}" for t in hashtags if t.strip("#").lower() != "shorts"]
    text, size = "", lambda t: len(t.encode("utf-16-le")) // 2  # o TikTok conta como UTF-16: emoji vale 2
    for word in " ".join([title.strip(), *tags]).split():
        if size(f"{text} {word}".strip()) > CAPTION:
            break  # corta entre palavras, nunca no meio de uma
        text = f"{text} {word}".strip()
    return text


def send_draft(video: Path, progress=lambda fraction, text: None, client: httpx.Client | None = None) -> str:
    """Envia o vídeo para a caixa de entrada do TikTok. Devolve o publish_id."""
    size = video.stat().st_size
    piece, count = chunks(size)
    with client or httpx.Client(timeout=120) as http:
        answer = http.post(f"{API}/post/publish/inbox/video/init/", headers={**_headers(http), "Content-Type": "application/json; charset=UTF-8"},
                           json={"source_info": {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": piece,
                                                 "total_chunk_count": count}})
        if answer.status_code != 200 or not (answer.json().get("data") or {}).get("upload_url"):
            raise RuntimeError(_problem(answer))
        data = answer.json()["data"]
        with video.open("rb") as source:
            for number in range(count):
                first = number * piece
                body = source.read(piece if number < count - 1 else size - first)
                headers = {"Content-Type": "video/mp4", "Content-Length": str(len(body)),
                           "Content-Range": f"bytes {first}-{first + len(body) - 1}/{size}"}
                for attempt in range(RETRIES):
                    try:
                        put = http.put(data["upload_url"], content=body, headers=headers)
                    except httpx.TransportError:
                        put = None
                    if put is not None and put.status_code < 500:
                        break
                    time.sleep(WAIT * 2 ** attempt)
                if put is None or put.status_code not in (201, 206):
                    raise RuntimeError("O envio para o TikTok parou no meio. Tente de novo." if put is None or put.status_code != 403
                                       else "O link de envio do TikTok venceu (1 hora). Tente de novo.")
                progress((number + 1) / count * 0.95, "Enviando para o TikTok")
    return data["publish_id"]


def status(publish_id: str, client: httpx.Client | None = None) -> tuple[str, str]:
    """(situação, motivo da falha) do envio."""
    with client or httpx.Client(timeout=30) as http:
        answer = http.post(f"{API}/post/publish/status/fetch/", json={"publish_id": publish_id},
                           headers={**_headers(http), "Content-Type": "application/json; charset=UTF-8"})
    found = answer.json().get("data") or {} if answer.status_code == 200 else {}
    return str(found.get("status", "")), str(found.get("fail_reason", ""))


# ---------------- Um corte do Pajau ----------------

def record(folder: Path, **changes) -> None:
    with youtube._LOCK:
        result = youtube.read_result(folder)
        result["tiktok"] = {**(result.get("tiktok") or {}), **changes}
        (folder / "resultado.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


def sent(folder: Path) -> dict | None:
    found = youtube.read_result(folder).get("tiktok") or {}
    return found if found.get("id") else None


def send(folder: Path, progress=lambda fraction, text: None, tries: int = 15, pause: float = 4.0) -> dict:
    """Manda o vídeo deste corte e espera o TikTok confirmar que chegou na caixa de entrada (até 1 minuto)."""
    record(folder, erro="")
    try:
        publish_id = send_draft(Path(youtube.read_result(folder)["video"]), progress)
    except Exception as error:
        record(folder, erro=str(error) or error.__class__.__name__)
        from .log import problem
        problem("tiktok.enviar", error, pasta=folder.name)
        raise
    record(folder, id=publish_id, situacao="enviando", conta=(account() or {}).get("nome", ""))
    for _ in range(tries):
        progress(0.97, "Esperando o TikTok confirmar")
        try:
            state, reason = status(publish_id)
        except (httpx.HTTPError, RuntimeError, ValueError):
            state, reason = "", ""
        if state in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
            record(folder, situacao="caixa" if state == "SEND_TO_USER_INBOX" else "postado")
            break
        if state == "FAILED":
            record(folder, situacao="falhou", erro=PROBLEMS.get(reason) or f"O TikTok recusou o vídeo ({reason or 'sem motivo'}).")
            from .log import problem
            problem("tiktok.situacao", f"FAILED: {reason}", pasta=folder.name)
            break
        time.sleep(pause)
    return sent(folder) or {}
