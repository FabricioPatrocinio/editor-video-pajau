"""Interface web do Pajau: FastAPI + Bootstrap + htmx (sem Node, tudo servido pelo Python).

Três telas, um botão principal em cada: Pedido → Conferir → Pronto.
"""
from __future__ import annotations

import html
import json
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from urllib.parse import quote, unquote

import httpx
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import tiktok, youtube
from ..log import problem, warnings as log_warnings
from ..channel import channel_prompt, channels, get_channel, last_used, refresh, remember, remove_channel, save_channel, set_language
from ..ai.style import load_style, save_style_text
from ..export.covers import COLORS, FONT_NAMES, FONTS, load_covers, restyle_cover, use_scene
from ..export.shorts import CORNERS, camera_moment, camera_timeline, load_settings, preview_frame, save_settings, video_size, with_camera
from ..export.effects import EFFECTS, moment
from ..export.transitions import TRANSITIONS, make_preview
from . import jobs, logic
from .history import past_requests, save_request
from .logic import (DURATION, asked_text, TRANSITION_NAMES, ai_label, briefing, clean_path, friendly_reason,
                    add_item, kept_items, live_dir, load_review, new_cut, parse_intervals, previous_lives, project_dir,
                    publication_parts, web_name,
                    save_review, swap_item, target_seconds, time_text, total_seconds)

HERE = Path(__file__).resolve().parent
app = FastAPI(title="Pajau", docs_url=None, redoc_url=None)


@app.exception_handler(Exception)
async def _crash(request: Request, error: Exception):
    """Erro inesperado numa tela: fica no registro (data/logs/erros.jsonl) e a pessoa vê uma mensagem curta."""
    problem(f"tela {request.method} {request.url.path}", error)
    return PlainTextResponse("Algo deu errado nesta tela. O detalhe ficou anotado em data/logs/erros.jsonl.", status_code=500)


@app.exception_handler(HTTPException)
async def _refused(request: Request, error: HTTPException):
    """Pedido recusado (análise não encontrada, opção inválida): também fica no registro, e a tela explica em vez de
    mostrar JSON. Arquivo solto que falta (miniatura) não tem mensagem própria e não é anotado."""
    if error.detail != "Not Found":
        problem(f"tela {request.method} {request.url.path}", str(error.detail), codigo=error.status_code)
    if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
        return HTMLResponse(f"<!doctype html><meta charset='utf-8'><title>Pajau</title><body style='font-family:sans-serif;"
                            f"padding:3rem'><h3>⚠️ {html.escape(str(error.detail))}</h3><p>O erro ficou anotado em "
                            f"data/logs/erros.jsonl.</p><a href='/'>← Voltar ao início</a>", status_code=error.status_code)
    return JSONResponse({"detail": error.detail}, status_code=error.status_code, headers=error.headers)


app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
app.mount("/fonts", StaticFiles(directory=HERE.parent / "assets" / "fonts"), name="fonts")
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.globals.update(time_text=time_text, quote=quote, friendly_reason=friendly_reason,
                             TRANSITION_NAMES=TRANSITION_NAMES, COLORS=COLORS, FONT_NAMES=FONT_NAMES)


def page(request: Request, template: str, **context) -> HTMLResponse:
    label, warning = ai_label()
    return templates.TemplateResponse(request, template, {"ai_label": label, "ai_warning": warning, **context})


def folder_of(name: str) -> Path:
    try:
        return project_dir(name)
    except FileNotFoundError:
        raise HTTPException(404, "Análise não encontrada.")


def file_url(folder: Path, path: str | Path) -> str:
    """Endereço de um arquivo da análise, com a data no fim para o navegador não usar cópia velha."""
    path = Path(path)
    relative = path.resolve().relative_to(folder.resolve())  # a pasta pode vir curta (output\...) e o arquivo completo
    return f"/arquivo/{quote(web_name(folder))}/{quote(relative.as_posix())}?v={int(path.stat().st_mtime)}"


@app.get("/uso", response_class=HTMLResponse)
def ai_usage(request: Request):
    """Quanto da IA já foi usado e quando renova (o selo no topo de todas as telas)."""
    from ..ai.quota import status
    return templates.TemplateResponse(request, "_uso.html", {"uso": status(), "ai_label": ai_label()[0]})


# ---------------- 1. Pedido ----------------

@app.get("/", response_class=HTMLResponse)
def home(request: Request, live: str = "", repetir: int = 0):
    chosen = None
    if live:
        from ..pipeline import video_path
        try:
            folder = live_dir(live)
            video = Path(video_path(folder))
            chosen = {"name": folder.name, "title": video.stem[:80], "path": str(video) if video.exists() else "",
                      "has_map": (folder / "mapa.json").exists()}
        except (FileNotFoundError, OSError, ValueError, KeyError):
            chosen = None
    mapped = [l for l in previous_lives(50) if l["has_map"] and l["video_ok"] and not l["name"].startswith("varias-lives-")]
    return page(request, "pedido.html", step=1, lives=previous_lives(), chosen=chosen, mapped=mapped,
                past=past_requests(logic.OUTPUT_DIR), repeat=bool(repetir), style=load_style()["estilo"],
                short=load_settings(), DURATION=DURATION, CORNERS=CORNERS, **_channel_context(last_used()))


def _channel_context(selected: str, panel: str = "", **extra) -> dict:
    """"Para qual canal?". Sem nenhum cadastrado, o cadastro já aparece aberto (com "Meu estilo", que costuma ser isso)."""
    known, channel = channels(), get_channel(selected)
    panel = panel or ("" if known else "novo")
    typed = {"who": channel["arroba"] or channel["endereco"] or channel["nome"], "about": channel["sobre"],
             "inspiring": channel["inspira"]} if panel == "editar" else {"who": "", "about": "" if known else load_style()["estilo"],
                                                                          "inspiring": ""}
    from .. import references
    read = {u: c for u, c in references._load().items() if u in references.handles(channel["inspira"])}
    extra.setdefault("outliers", references.outliers(read, "9:16")[:5] + references.outliers(read, "16:9")[:5])
    extra.setdefault("medians", references.medians(read))
    from ..language import CHOICES
    return {"channels": known, "channel": channel, "panel": panel, "languages": CHOICES, **typed, **extra}


def _channel_box(request: Request, **context) -> HTMLResponse:
    return templates.TemplateResponse(request, "_canal.html", context)


@app.get("/canais", response_class=HTMLResponse)
def choose_channel(request: Request, canal: str = "", painel: str = ""):
    return _channel_box(request, **_channel_context(canal, painel))


@app.post("/canais", response_class=HTMLResponse)
def set_channel(request: Request, canal_id: str = Form(""), canal: str = Form(""), canal_quem: str = Form(""),
                canal_sobre: str = Form(""), canal_inspira: str = Form("")):
    first = not channels()
    try:
        saved = save_channel(canal_quem, canal_sobre, canal_id, canal_inspira)
        from .. import references
        references.refresh(references.handles(saved["inspira"]), stats=_public_stats(saved["id"]))  # já mostra a mediana
    except RuntimeError as error:
        return _channel_box(request, **_channel_context(canal_id or canal, "editar" if canal_id else "novo",
                                                        who=canal_quem, about=canal_sobre, error=str(error)))
    style = load_style()["estilo"]
    moved = first and bool(style) and style == canal_sobre.strip()
    if moved:  # o texto virou a descrição deste canal: deixar em "Meu estilo" valeria para os outros também
        save_style_text("")
    return _channel_box(request, **_channel_context(saved["id"]), moved=moved)


@app.post("/canais/idioma", response_class=HTMLResponse)
def channel_language(request: Request, canal: str = Form(""), idioma: str = Form("pt")):
    from .. import language
    if idioma not in language.CHOICES:
        raise HTTPException(400, "Idioma desconhecido.")
    set_language(canal, idioma)
    return _channel_box(request, **_channel_context(canal))


@app.post("/canais/remover", response_class=HTMLResponse)
def delete_channel(request: Request, canal_id: str = Form("")):
    remove_channel(canal_id)
    return _channel_box(request, **_channel_context(""))


@app.post("/escolher-arquivo")
def pick_file():
    """Abre a janela "Abrir arquivo" do sistema, aqui no seu PC. O vídeo não é copiado."""
    from .files import can_choose, choose_file
    if not can_choose():
        return JSONResponse({"caminho": "", "sem_janela": True})
    return JSONResponse({"caminho": choose_file(), "sem_janela": False})


@app.get("/videos-recentes", response_class=HTMLResponse)
def recent(request: Request):
    from .files import recent_videos
    return templates.TemplateResponse(request, "_recentes.html", {"videos": recent_videos()})


def _shorts_from_form(form) -> dict:
    return {"layout": form.get("layout", "jogo"), "zoom": float(form.get("zoom") or 35),
            "follow": form.get("seguir") == "on", "subtitles": form.get("legenda") == "on",
            "punch": form.get("reacoes") == "on", "smart": form.get("camera_ia") == "on",
            "corner": form.get("canto", CORNERS[0]), "camera_size": float(form.get("camera") or 25),
            "camera_height": float(form.get("camera_altura") or 42)}


@app.post("/video-escolhido", response_class=HTMLResponse)
def chosen_video(request: Request, caminho: str = Form("")):
    """O vídeo escolhido, com imagem, nome e duração: é o que a pessoa reconhece (o caminho fica escondido)."""
    from ..download.youtube import probe_video
    from .files import size_text
    source = Path(clean_path(caminho))
    context = {"name": source.name, "problem": "", "info": ""}
    try:
        length = float(probe_video(source)["duration"])
        context["info"] = f"{time_text(length)} · {size_text(source.stat().st_size)}"
        out = Path("data") / "video-escolhido.jpg"
        out.parent.mkdir(exist_ok=True)
        subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-y", "-v", "error", "-ss", f"{length / 3:.1f}", "-i", str(source),
                        "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "4", str(out)], check=True)
        context["image"] = f"/video-escolhido.jpg?v={time.time_ns()}"
        if _is_vertical(str(source)):
            context["problem"] = VERTICAL_SOURCE
    except (OSError, subprocess.CalledProcessError, KeyError, ValueError):
        context["problem"] = "Não consegui abrir este vídeo. Escolha outro."
    return templates.TemplateResponse(request, "_video.html", context)


@app.get("/video-escolhido.jpg")
def chosen_video_image():
    return FileResponse(Path("data") / "video-escolhido.jpg")


@app.post("/procurar-camera")
def search_camera(caminho: str = Form("")):
    """Procura a webcam assim que o vídeo é escolhido, para a tela já abrir com o layout certo."""
    from ..analysis.camera import cameras_for
    source = clean_path(caminho)
    try:
        return JSONResponse({"cameras": 0 if _is_vertical(source) else len(cameras_for(source))})
    except (OSError, subprocess.CalledProcessError, KeyError, ValueError):
        return JSONResponse({"cameras": 0})


@app.post("/previa-short", response_class=HTMLResponse)
async def short_preview(request: Request):
    form = await request.form()
    return await run_in_threadpool(_short_preview, clean_path(form.get("caminho", "")), _shorts_from_form(form))


def _short_preview(source: str, settings: dict) -> HTMLResponse:
    """A foto de como o Short fica. Roda fora da fila da tela: procurar a câmera numa live longa leva alguns segundos."""
    if not source or not Path(source).exists():
        return HTMLResponse('<small class="muted">Escolha o vídeo para ver como fica.</small>')
    if _is_vertical(source):
        return HTMLResponse(f'<small class="text-warning">⚠️ {VERTICAL_SOURCE}</small>')
    from ..download.youtube import probe_video
    out = Path("data") / "previa-short.jpg"
    try:
        settings = with_camera(source, settings)
        preview_frame(source, camera_moment(settings, probe_video(source)["duration"] / 3), settings, out)
    except (OSError, subprocess.CalledProcessError, KeyError, ValueError):
        return HTMLResponse('<small class="text-warning">Não consegui montar a prévia deste vídeo.</small>')
    note = ""
    if settings["layout"] == "camera":
        places = len(settings.get("cameras") or [])
        note = ("Não achei a câmera sozinho. Diga o canto em \"A câmera está errada?\"." if not places else
                "Ajuste a largura até aparecer só a câmera." if not settings.get("camera_found") else
                "Sua câmera muda de lugar no vídeo: o Short acompanha." if places > 1 else "")
        if places:
            note += " Quando ela não está na tela, aparece a cena inteira."
    return HTMLResponse(f'<img src="/previa-short.jpg?v={time.time_ns()}" class="pj-short-preview" alt="Como o Short vai ficar">'
                        f'<small class="muted d-block mt-2">{note.strip()}</small>')


@app.get("/previa-short.jpg")
def short_preview_image():
    return FileResponse(Path("data") / "previa-short.jpg")


VERTICAL_SOURCE = ("Este vídeo já é vertical: parece um Short pronto. Escolha a gravação original (horizontal), "
                   "senão o recorte sai em cima de outro recorte.")


def _is_vertical(source: str) -> bool:
    try:
        width, height = video_size(source)
    except (subprocess.CalledProcessError, ValueError):
        return False  # quem abre o vídeo depois explica o erro
    return height > width


# Pedidos lidos e esperando a pessoa confirmar (só enquanto o Pajau está aberto).
DRAFTS: dict[str, dict] = {}
SHORT_SOURCE = 300  # gravação de até 5 min: pode ser um vídeo já pronto, e picotar estraga a música


@app.post("/analisar")
async def analyze(request: Request):
    """Lê o pedido (a ficha). Se o texto muda algo da tela, pergunta antes de gastar; senão, já começa a análise."""
    from ..ai import intent
    form = await request.form()
    save_request(form)
    aspect = "9:16" if form.get("formato") == "9:16" else "16:9"
    if form.get("estilo") is not None:
        save_style_text(form.get("estilo", ""))
    shorts = _shorts_from_form(form)
    save_settings({**load_settings(), **shorts, "aspect": aspect})
    draft = {"source": clean_path(form.get("caminho", "")), "aspect": aspect,
             "seconds": target_seconds(form.get("duracao") or DURATION[aspect]["value"], aspect),
             "count": max(1, min(5, int(form.get("quantidade") or 1))) if aspect == "9:16" else 1,
             "request": form.get("pedido", "").strip(), "game": form.get("jogo", ""), "avoid": form.get("ignorar", ""),
             "skip": parse_intervals(form.get("pular", "")), "shorts": shorts,
             "whole": form.get("inteiro") == "on", "reuse_map": form.get("refazer_mapa") != "on",
             "quality": form.get("qualidade") == "on", "style_mode": form.get("modo_estilo") == "on",
             "channel": get_channel(form.get("canal", ""))}
    remember(draft["channel"]["id"])

    def read(job: jobs.Job) -> str:
        from ..ai.config import check_ai_ready
        if not draft["source"] or not Path(draft["source"]).exists():
            raise RuntimeError("Não achei o vídeo no PC. Escolha ele de novo.")
        if _is_vertical(draft["source"]):
            raise RuntimeError(VERTICAL_SOURCE)
        problem = check_ai_ready()
        if problem:
            raise RuntimeError(problem)
        draft["channel"] = refresh(draft["channel"]["id"])
        from .. import references
        references.refresh(references.handles(draft["channel"].get("inspira", "")),  # uma vez por dia; fora do ar não trava
                           stats=_public_stats(draft["channel"]["id"]))
        style = "\n".join(t for t in (load_style()["estilo"], draft["channel"]["sobre"]) if t)
        sheet, _ = intent.read_request(draft["request"], draft["avoid"], style)
        sheet["inteiro"] = sheet["inteiro"] or draft["whole"]
        sheet = intent.apply_style({**sheet, "modo_estilo": sheet["modo_estilo"] or draft["style_mode"]})
        draft["sheet"] = sheet
        from ..download.youtube import probe_video
        try:
            length = float(probe_video(draft["source"])["duration"])
        except (subprocess.CalledProcessError, KeyError, ValueError):
            raise RuntimeError("Não consegui abrir esse vídeo. O arquivo está completo?")
        draft["aspect"], draft["seconds"], draft["count"], changes = intent.resolve(
            sheet, draft["aspect"], draft["seconds"], draft["count"], length, draft["whole"])
        if length <= SHORT_SOURCE and not sheet["inteiro"]:
            changes.append(f"Este vídeo já é curto ({time_text(length)}). Se ele já está editado ou tem música de fundo, "
                           "ligue \"Sem cortes no meio\" aqui embaixo.")
        from ..ai import who
        from ..pipeline import live_output
        people = {}
        if not sheet["inteiro"]:
            job.report(0.5, "Vendo quem é o personagem e quem são os inimigos…")
            draft["live"] = live_output(Path(draft["source"])).resolve()
            people = who.identify(draft["source"], draft["live"], length, draft["game"])
        draft["who"] = people if people.get("tem_luta") and not people.get("confirmado") else {}
        # Pergunta antes de gastar: pedido com duas leituras, ou a primeira vez deste personagem.
        if not changes and not sheet["duvida"] and not draft["who"]:
            return _start_analysis(draft)
        key = uuid.uuid4().hex[:12]
        DRAFTS[key] = {**draft, "changes": changes}
        return f"/entendi/{key}"

    job_id = jobs.start("Entendendo o seu pedido", jobs.REQUEST_STEPS, read)
    return RedirectResponse(f"/progresso/{job_id}", status_code=303)


@app.get("/entendi/{key}", response_class=HTMLResponse)
def understood(request: Request, key: str):
    draft = DRAFTS.get(key)
    if not draft:
        return RedirectResponse("/", status_code=303)
    from ..ai.intent import chips
    rest = chips({**draft["sheet"], "inteiro": False, "proibir": [], "proibir_outros": [], "comeco": "", "fim": "", "transicoes": []},
                 draft["aspect"], draft["seconds"], draft["count"])[2:]
    return page(request, "entendi.html", step=1, key=key, draft=draft, sheet=draft["sheet"], DURATION=DURATION, rest=rest)


@app.get("/quem/{key}.jpg")
def who_photo(key: str):
    """A foto em que a IA achou o personagem do jogador."""
    draft = DRAFTS.get(key) or {}
    photo = draft["live"] / "quem" / f"{int(draft['who'].get('foto') or 1)}.jpg" if draft.get("who") else None
    if not photo or not photo.is_file():
        raise HTTPException(404)
    return FileResponse(photo)


@app.post("/comecar/{key}")
async def begin(request: Request, key: str):
    """A ficha confirmada (e corrigida, se precisou): agora sim começa a análise."""
    from ..ai import intent
    draft = DRAFTS.get(key)
    if not draft:
        return RedirectResponse("/", status_code=303)
    form = await request.form()
    answer = str(form.get("duvida") or "").strip()
    if answer in draft["sheet"].get("duvida_opcoes", []):  # a resposta vira parte do pedido, para todas as IAs
        draft = {**draft, "request": f"{draft['request']}\n(Esclarecendo: {answer}.)"}
    if draft.get("who") and str(form.get("quem_personagem") or "").strip():
        from ..ai import who
        fixed = {name: str(form.get(f"quem_{name}") or "").strip()[:400] for name in ("jogo", "personagem", "aparencia", "vida",
                                                                                     "inimigos")}
        who.confirm(draft["live"], {**draft["who"], **fixed})
        draft = {**draft, "game": draft["game"] or fixed["jogo"]}
    aspect = "9:16" if form.get("formato") == "9:16" else "16:9"
    limits = DURATION[aspect]
    try:
        value = float(str(form.get("duracao") or limits["value"]).replace(",", "."))
    except ValueError:
        value = limits["value"]
    seconds = target_seconds(max(limits["min"], min(limits["max"], value)), aspect)
    sheet = {**draft["sheet"], "formato": aspect, "duracao_segundos": round(seconds),
             "inteiro": form.get("inteiro") == "on",
             "proibir": [r for r in ("golpe sofrido", "morte") if r in form.getlist("proibir")],
             "proibir_outros": form.getlist("proibir_outros"),
             "comeco": form.get("comeco", "").strip()[:200], "fim": form.get("fim", "").strip()[:200],
             "transicoes": [t for t in form.getlist("transicoes") if t in TRANSITIONS]}
    count = max(1, min(5, int(form.get("quantidade") or 1))) if aspect == "9:16" and not sheet["inteiro"] else 1
    if sheet["inteiro"] and not draft["sheet"]["inteiro"]:  # ligou aqui: a duração que estava na tela não vale
        seconds = float(intent.MAX_SECONDS[aspect])
    del DRAFTS[key]
    return RedirectResponse(_start_analysis({**draft, "aspect": aspect, "seconds": seconds, "count": count,
                                             "sheet": sheet}), status_code=303)


def _public_stats(key: str):
    """Ler views de Shorts de outros canais pela API, se este canal tem conta conectada."""
    return (lambda ids: youtube.public_stats(ids, key)) if youtube.account(key) else None


def _inspiration(channel: dict, aspect: str) -> tuple[str, list[str]]:
    """O resumo dos canais que inspiram, para a IA, e os nomes deles para a tela (#56)."""
    from .. import references
    urls = references.handles(channel.get("inspira", ""))
    read = {u: c for u, c in references._load().items() if u in urls}
    text = references.prompt(read, aspect)
    return text, sorted({p["canal"] for p in references.outliers(read, aspect)[:8]}) if text else []


def _start_analysis(draft: dict) -> str:
    """Começa a análise com tudo já decidido. Devolve o endereço da tela de progresso."""
    from ..ai.intent import chips, for_planner, full_avoid
    source, aspect, target, count, sheet = (draft[k] for k in ("source", "aspect", "seconds", "count", "sheet"))
    request_text, game, skip, reuse_map = (draft[k] for k in ("request", "game", "skip", "reuse_map"))
    duration = target if aspect == "9:16" else round(target / 60, 2)
    avoid = full_avoid(draft["avoid"], sheet)
    shorts = dict(draft["shorts"])
    for field, name in (("legenda", "subtitles"), ("zoom_reacoes", "punch")):
        if sheet[field]:
            shorts[name] = sheet[field] == "sim"
    channel = draft["channel"]
    tags = chips(sheet, aspect, target, count) + ([f"📺 {channel['nome']}"] if channel["id"] else [])
    if inspired := _inspiration(channel, aspect)[1]:
        tags.append(f"💡 Inspirado em {', '.join(inspired)}")
    if channel.get("idioma", "pt") != "pt":
        from ..language import CHOICES
        tags.append(f"🌎 {CHOICES[channel['idioma']]}")

    def work(job: jobs.Job) -> str:
        from datetime import datetime

        from ..pipeline import analysis_mode, find_candidates, find_segments_with_map, muted_warning, share
        # Sem cortes no meio não há momento para escolher: o aviso de Short ("comece direto na ação") só atrapalha.
        brief = briefing(game, request_text, "16:9" if sheet["inteiro"] else aspect, duration)
        wishes = f" {for_planner(sheet)}".rstrip()  # o mapa também precisa achar o começo e o fim pedidos
        if channel["sobre"]:
            wishes += f" (Só contexto, o pedido vence: o vídeo é para um canal assim: {channel['sobre']})"
        if count > 1:
            brief += (f" Quero {count} Shorts diferentes desta live, de {target:.0f} s cada. Em cada segmento usar=true, preencha "
                      f"\"short\" com o número dele, de 1 a {count}. Cada Short precisa de material próprio e com folga: uma luta "
                      f"ou situação inteira, com pelo menos {3 * target:.0f} s no total, e não só o auge. Se o pedido descreve tipos "
                      "diferentes de Short, um número para cada tipo. Se é tudo sobre uma luta só, divida a luta entre eles "
                      "(por fase ou por tempo), e cada parte com um bom final.")
        report = lambda f, t: job.report(f * 0.9, t)
        if analysis_mode() == "mapa" or sheet["inteiro"]:
            output, candidates, summary = find_segments_with_map(source, brief + wishes, avoid, target * count, skip,
                                                                 progress=report, reuse_map=reuse_map,
                                                                 whole=sheet["inteiro"],
                                                                 each=target if aspect == "9:16" else 0.0, game=game)
            if not candidates:
                raise RuntimeError(f"A IA não achou trechos para o pedido. {summary}")
        else:
            output, candidates = find_candidates(source, target * count, skip, progress=report)
            candidates = sorted(candidates, key=lambda c: c.score, reverse=True)
        live = Path(output).resolve()
        info = {"pedido": request_text, "jogo": game, "aspect": aspect, "duracao": duration, "canal": channel["id"]}
        extra = {"aspect": aspect, "duration": duration, "shorts": shorts, "sheet": sheet, "chips": tags,
                 "quality": draft.get("quality", True), "language": channel.get("idioma", "pt"),
                 "channel": "\n".join(t for t in (channel_prompt(channel, aspect), learned(aspect, channel["id"]),
                                                   _inspiration(channel, aspect)[0]) if t),
                 "warning": " ".join(w for w in (sheet.get("aviso", "").replace("⚠️ ", ""), muted_warning(live)) if w)}
        if count == 1:
            folder = _make_cut(live, candidates, brief, avoid, target, info, extra,
                               lambda f, t: job.report(0.9 + 0.06 * f, t))
            return f"/conferir/{quote(web_name(folder))}"

        # Vários Shorts: cada um com o seu material, plano, gancho e capa, sem repetir cena do outro.
        batch = datetime.now().strftime("%Y%m%d-%H%M%S")
        single = briefing(game, request_text, aspect, duration) 
        chosen = share(candidates, count, target)
        made, used = 0, []
        for number, group in enumerate(chosen, 1):
            job.report(0.9 + 0.09 * (number - 1) / len(chosen), f"A IA está montando o Short {number} de {len(chosen)}…")
            own = (f" O pedido vale para {len(chosen)} Shorts; monte só o {number}, com estes candidatos. Se ele descreve tipos "
                   "diferentes de Short, siga a parte que combina com eles e ignore as outras.")
            try:
                folder = _make_cut(live, group, single + own, avoid, target,
                                   {**info, "pedido": f"{request_text} · Short {number}", "lote": batch}, extra, used=used)
                used += [(i["start"], i["end"]) for i in load_review(folder)["items"] if not i.get("reserva")]
                made += 1
            except RuntimeError:
                continue  # a IA não aproveitou esse momento; segue com os outros
        if not made:
            raise RuntimeError("A IA não conseguiu montar nenhum Short com esses momentos.")
        return f"/lote/{quote(live.name)}/{batch}"

    job_id = jobs.start("Analisando a sua live", jobs.ANALYSIS_STEPS, work, tags)
    return f"/progresso/{job_id}"


def _make_cut(live: Path, candidates: list, brief: str, avoid: str, target: float, info: dict, extra: dict,
              progress=lambda fraction, text: None, used: list[tuple[float, float]] = ()) -> Path:
    """Um vídeo novo da live: pasta própria, plano da IA e o estado da conferência."""
    from dataclasses import asdict

    from ..pipeline import plan_with_ai
    folder = new_cut(live, info)
    (folder / "candidates.json").write_text(json.dumps([asdict(c) for c in candidates], ensure_ascii=False),
                                            encoding="utf-8")
    plan = plan_with_ai(folder, candidates, brief, avoid, target, info["aspect"], progress=progress,
                        sheet=extra["sheet"], channel=extra["channel"], used=list(used), quality=extra.get("quality", True),
                        choice=extra.get("language", "pt"))
    if not plan.items:
        shutil.rmtree(folder, ignore_errors=True)
        raise RuntimeError(f"A IA não escolheu nenhum trecho. {plan.summary}")
    review = load_review(folder)
    from .. import references
    channel = get_channel(info.get("canal", ""))
    read = {u: c for u, c in references._load().items() if u in references.handles(channel["inspira"])}
    titles = (review.get("publication") or {}).get("titles") or []
    kept = [t for t in titles if not references.too_close(t, read)]  # título quase igual ao de outro canal não passa
    if read and kept != titles:
        review["publication"] = {**review["publication"], "titles": kept or [next(
            (i["chapter"] for i in review["items"] if i.get("chapter")), "Melhores momentos")]}
    warning = extra.get("warning")
    review.update(aspect=extra["aspect"], duration=extra["duration"], shorts=extra["shorts"], usage=plan.usage,
                  roteiro=getattr(plan, "script", {}),
                  chips=extra["chips"], whole=extra["sheet"]["inteiro"], estilo=bool(extra["sheet"].get("modo_estilo")), tutorial=bool(extra["sheet"].get("tutorial")),
                  summary=(f"⚠️ {warning} " if warning else "") + plan.summary)
    save_review(folder, review)
    return folder


# ---------------- Várias lives (#57) ----------------

def _same_site(request: Request) -> None:
    same_site(request)  # a de verdade fica mais abaixo, com o YouTube


@app.post("/juntar", dependencies=[Depends(_same_site)])
async def join_lives(request: Request):
    from .. import compilation
    form = await request.form()
    lives = [live_dir(name) for name in form.getlist("live")]
    if len(lives) < 2:
        raise HTTPException(400, "Marque pelo menos 2 lives.")
    lives.sort(key=lambda l: l.name)  # a ordem das gravações é a do jogo
    game, channel = str(form.get("jogo") or "").strip(), str(form.get("canal") or "")

    def work(job: jobs.Job) -> str:
        folder = compilation.prepare(lives, game, logic.OUTPUT_DIR, job.report)
        data = json.loads((folder / compilation.GROUPS).read_text(encoding="utf-8"))
        (folder / compilation.GROUPS).write_text(json.dumps({**data, "canal": channel}, ensure_ascii=False, indent=1),
                                                 encoding="utf-8")
        return f"/juntar/{quote(folder.name)}"
    return RedirectResponse(f"/progresso/{jobs.start('Juntando as lives', jobs.ANALYSIS_STEPS, work)}", status_code=303)


def _joined(name: str) -> tuple[Path, dict, dict[str, Path]]:
    from .. import compilation
    folder = live_dir(name)
    try:
        data = json.loads((folder / compilation.GROUPS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise HTTPException(404, "Não achei essas lives juntas.")
    return folder, data, {n: live_dir(n) for n in data["lives"] if (logic.OUTPUT_DIR / n / "project.json").exists()}


@app.get("/juntar/{name}", response_class=HTMLResponse)
def joined_page(request: Request, name: str):
    from .. import compilation
    folder, data, lives = _joined(name)
    chosen, _ = compilation.items(data, lives)
    seconds = sum(i["end"] - i["start"] for i in chosen)
    when = {n: n[:10] if n[:4].isdigit() else n[:24] for n in data["lives"]}
    return page(request, "juntar.html", step=1, name=folder.name, data=data, when=when, total=time_text(seconds),
                notes=compilation.check(list(lives.values()), seconds))


@app.post("/juntar/{name}", dependencies=[Depends(_same_site)])
async def joined_build(request: Request, name: str):
    """Grava os nomes e as tentativas escolhidas e monta o vídeo para conferir."""
    from .. import compilation, language
    folder, data, lives = _joined(name)
    form = await request.form()
    merged: dict[str, dict] = {}
    for number, boss in enumerate(data["bosses"]):
        boss["nome"] = " ".join(str(form.get(f"nome-{number}") or boss["nome"]).split())[:60] or boss["nome"]
        boss["incluir"] = form.get(f"incluir-{number}") == "on"
        boss["escolhida"] = str(form.get(f"tentativa-{number}") or boss.get("escolhida") or "")
        same = merged.get(boss["nome"].lower())
        if same:  # o mesmo boss com outro nome em outra live: vira um só, fica a escolha do primeiro
            same["tentativas"] += boss["tentativas"]
            same["encontro"] += boss["encontro"]
            same["vitoria"] += boss["vitoria"]
            same["incluir"] = same["incluir"] or boss["incluir"]
            if not same["escolhida"] or not same["incluir"]:
                same["escolhida"] = boss["escolhida"]
        else:
            merged[boss["nome"].lower()] = boss
    data["bosses"] = list(merged.values())
    (folder / compilation.GROUPS).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    chosen, spare = compilation.items(data, lives)
    if not chosen:
        raise HTTPException(400, "Escolha pelo menos um boss.")
    channel = get_channel(data.get("canal", ""))

    def work(job: jobs.Job) -> str:
        from ..pipeline import write_publication
        job.report(0.3, "Conferindo os feitos em todas as lutas…")
        feats = compilation.proven(data, chosen, lives)
        job.report(0.5, "A IA está escrevendo o título e a descrição…")
        pub, usage = compilation.publication(data, chosen, feats, channel_prompt(channel, "16:9"), channel.get("idioma", "pt"))
        if language.second(pub.get("idioma", "pt")):
            from ..ai.translate import translate
            try:
                pub["traducao"], _ = translate(pub, [i["chapter"] for i in chosen], language.second(pub["idioma"]))
            except Exception as error:
                problem("ia.traducao", error, pasta=folder.name)
        (folder / "ia-plan.json").write_text(json.dumps({
            "provider": "", "briefing": f"Todos os bosses: {', '.join(b['nome'] for b in data['bosses'] if b['incluir'])}",
            "summary": f"{len({i['chapter'] for i in chosen})} bosses, a melhor vitória de cada, de {len(lives)} lives.",
            "usage": f"{data.get('uso', '')} · publicação: {usage}", "approved": chosen, "reservas": spare,
            "publication": pub}, ensure_ascii=False, indent=2), encoding="utf-8")
        (folder / "revisao.json").unlink(missing_ok=True)  # monta a conferência de novo com as escolhas novas
        review = load_review(folder)
        review.update(aspect="16:9", duration=round(sum(i["end"] - i["start"] for i in chosen) / 60, 1),
                      chips=[f"🎬 {len(lives)} lives", f"⚔️ {len({i['chapter'] for i in chosen})} bosses"])
        save_review(folder, review)
        (folder / "pedido.json").write_text(json.dumps({"pedido": review["chips"][1] + " · a melhor luta de cada",
                                                        "jogo": data.get("jogo", ""), "aspect": "16:9", "canal": channel["id"]},
                                                       ensure_ascii=False), encoding="utf-8")
        write_publication(folder, pub, chosen, "16:9")
        return f"/conferir/{quote(web_name(folder))}"
    return RedirectResponse(f"/progresso/{jobs.start('Montando o vídeo', jobs.ANALYSIS_STEPS, work)}", status_code=303)


# ---------------- Progresso ----------------

@app.get("/progresso/{job_id}", response_class=HTMLResponse)
def progress_page(request: Request, job_id: str):
    job = jobs.JOBS.get(job_id)
    if not job:
        return RedirectResponse("/", status_code=303)
    return page(request, "progresso.html", step=3 if job.steps is jobs.UPLOAD_STEPS else 1 if job.steps in (jobs.REQUEST_STEPS, jobs.ANALYSIS_STEPS) else 2, job=job, job_id=job_id)


@app.get("/progresso/{job_id}/estado", response_class=HTMLResponse)
def progress_state(request: Request, job_id: str):
    job = jobs.JOBS.get(job_id)
    if job and job.done:
        return Response(headers={"HX-Redirect": job.result_url})
    return templates.TemplateResponse(request, "_progresso.html", {"job": job, "job_id": job_id})


# ---------------- 2. Conferir ----------------

def _review_context(folder: Path, review: dict, selected: int) -> dict:
    kept = kept_items(review)
    return {"name": web_name(folder), "review": review, "selected": selected, "publishes": _will_publish(folder), "asked": asked_text(folder), "kept_count": len(kept),
            "kept_time": time_text(total_seconds(kept)), "transitions": list(TRANSITIONS), "effects": EFFECTS,
            "spares": [(i, item) for i, item in enumerate(review["items"]) if item.get("reserva")]}


@app.get("/conferir/{name}", response_class=HTMLResponse)
def review_page(request: Request, name: str, trecho: int = 0):
    folder = folder_of(name)
    review = load_review(folder)
    from ..pipeline import video_path
    missing = not all(Path(v).exists() for v in {video_path(folder)} | {i["source"] for i in review["items"] if i.get("source")})
    return page(request, "conferir.html", step=2, missing=missing, batch_nav=_batch_nav(folder),
                **_review_context(folder, review, trecho if 0 <= trecho < len(review["items"]) else 0))


@app.post("/conferir/{name}/religar")
def relink(name: str, caminho: str = Form("")):
    folder = folder_of(name)
    source = clean_path(caminho)
    if Path(source).exists():
        project = json.loads((folder / "project.json").read_text(encoding="utf-8"))
        project["video_path"] = str(Path(source).resolve())
        (folder / "project.json").write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
    return RedirectResponse(f"/conferir/{quote(name)}", status_code=303)


@app.get("/conferir/{name}/miniatura/{index}.jpg")
def thumbnail(name: str, index: int):
    folder = folder_of(name)
    item = load_review(folder)["items"][index]
    path = folder / "miniaturas" / f"{item['start']:.1f}-{item['end']:.1f}{_tag(item)}.jpg"
    if not path.exists():
        from ..pipeline import video_path
        path.parent.mkdir(parents=True, exist_ok=True)
        middle = item["start"] + min(3.0, (item["end"] - item["start"]) / 2)
        subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-y", "-v", "error", "-ss", f"{middle:.2f}", "-i",
                        logic.item_video(folder, item), "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "4", str(path)],
                       check=True)
    return FileResponse(path, headers={"Cache-Control": "no-cache"})  # o trecho desta posição pode ser trocado


def _tag(item: dict) -> str:
    """Trechos de lives diferentes podem ter o mesmo horário: o nome do arquivo leva a gravação."""
    import hashlib
    return f"-{hashlib.sha1(item['source'].encode()).hexdigest()[:6]}" if item.get("source") else ""


def _player(request: Request, folder: Path, review: dict, index: int) -> HTMLResponse:
    item = review["items"][index]
    stem = f"{item['start']:.1f}-{item['end']:.1f}{_tag(item)}"
    video_path = lambda folder: logic.item_video(folder, item)
    effect = f"{item['effect']}{item['impact']:.1f}" if moment({"effect": "", **item}) is not None else ""
    if review.get("aspect") == "9:16":  # a prévia do Short é o Short: vertical e com o enquadramento escolhido
        import hashlib

        from ..export.shorts import preview_clip
        look = hashlib.sha1(json.dumps([review.get("shorts"), item.get("focus"), effect], sort_keys=True).encode()).hexdigest()[:8]
        preview = preview_clip(video_path(folder), item["start"], item["end"], review.get("shorts") or {},
                               float(item.get("focus", 0.5)), folder / "previas" / f"short-{stem}-{look}.mp4", item)
    else:
        preview = make_preview(video_path(folder), item["start"], item["end"],
                               folder / "previas" / f"{stem}{effect and '-' + effect}.mp4", item)
    from ..export.effects import moved, sections
    slow = sections({"effect": "", "impact": 0, **item})
    context = {**_review_context(folder, review, index), "item": item, "index": index,
               "preview_url": file_url(folder, preview),  # a prévia tem a câmera lenta: o passo cai mais tarde nela
               "seeks": [round(moved(float(s["em"]) - item["start"], slow), 2) for s in item.get("steps") or []]}
    return templates.TemplateResponse(request, "_player.html", context)


@app.get("/conferir/{name}/trecho/{index}", response_class=HTMLResponse)
def select_clip(request: Request, name: str, index: int):
    folder = folder_of(name)
    return _player(request, folder, load_review(folder), index)


@app.post("/conferir/{name}/trecho/{index}/alternar", response_class=HTMLResponse)
def toggle_clip(request: Request, name: str, index: int):
    folder = folder_of(name)
    review = load_review(folder)
    kept = set(review["kept"])
    kept.symmetric_difference_update({index})
    review["kept"] = sorted(kept)
    save_review(folder, review)
    context = {**_review_context(folder, review, index), "item": review["items"][index], "index": index}
    return templates.TemplateResponse(request, "_clip.html", {**context, "oob": True})


@app.post("/conferir/{name}/trecho/{index}/trocar")
def swap_clip(name: str, index: int, por: int = Form(...)):
    folder = folder_of(name)
    review = load_review(folder)
    try:
        swap_item(review, index, por)
    except IndexError:
        raise HTTPException(400, "Essa troca não é possível.")
    save_review(folder, review)
    return RedirectResponse(f"/conferir/{quote(name)}?trecho={index}", status_code=303)


@app.post("/conferir/{name}/trecho/{index}/incluir")
def include_clip(name: str, index: int):
    folder = folder_of(name)
    review = load_review(folder)
    try:
        place = add_item(review, index)
    except IndexError:
        raise HTTPException(400, "Esse trecho não é uma reserva.")
    save_review(folder, review)
    return RedirectResponse(f"/conferir/{quote(name)}?trecho={place}", status_code=303)


@app.post("/conferir/{name}/trecho/{index}/ajustar", response_class=HTMLResponse)
def adjust_clip(request: Request, name: str, index: int, campo: str = Form(""), delta: float = Form(0),
                transicao: str = Form(""), efeito: str | None = Form(None)):
    folder = folder_of(name)
    review = load_review(folder)
    item = review["items"][index]
    if campo in ("start", "end"):
        changed = {**item, campo: max(0.0, item[campo] + delta)}
        if changed["end"] - changed["start"] >= 3:
            review["items"][index] = changed
    if transicao in TRANSITIONS:
        review["items"][index]["transition"] = transicao
    if efeito in EFFECTS:
        item = review["items"][index] = {**review["items"][index], "effect": efeito}
        if efeito and moment(item) is None:  # ainda sem golpe marcado: usa o som mais forte do trecho
            from ..export.shorts import reaction_peaks
            loud = reaction_peaks(logic.item_video(folder, item), item["start"], item["end"], 1)
            item["impact"] = round(item["start"] + (loud[0] if loud else (item["end"] - item["start"]) / 2), 2)
    save_review(folder, review)
    return _player(request, folder, review, index)


@app.post("/conferir/{name}/trecho/{index}/passo", response_class=HTMLResponse)
def edit_step(request: Request, name: str, index: int, n: int = Form(-1), texto: str | None = Form(None),
              efeito: str | None = Form(None), delta: float = Form(0), remover: str = Form(""),
              forma: str | None = Form(None)):
    """Modo tutorial: muda, tira ou acrescenta um passo (texto, hora, se a imagem congela e o círculo ou a seta).
    n = -1 acrescenta."""
    folder = folder_of(name)
    review = load_review(folder)
    item = review["items"][index]
    steps = [dict(s) for s in item.get("steps") or []]
    low, high = item["start"] + 0.2, item["end"] - 0.2
    if n == -1:
        steps.append({"em": round((item["start"] + item["end"]) / 2, 2), "texto": " ".join((texto or "").split())[:60]
                      or "Novo passo", "efeito": "congelar" if efeito == "congelar" else ""})
    elif 0 <= n < len(steps):
        if remover:
            steps.pop(n)
        else:
            step = steps[n]
            if texto is not None and texto.strip():
                step["texto"] = " ".join(texto.split())[:60]
            if efeito in ("", "congelar"):
                step["efeito"] = efeito
            if forma == "nenhuma":
                for key in ("forma", "x", "y"):
                    step.pop(key, None)
            elif forma in ("circulo", "seta"):  # sem ponto da IA, aponta o centro, onde o jogador costuma estar
                step.update(forma=forma, x=step.get("x") or 0.5, y=step.get("y") or 0.5)
            step["em"] = round(max(low, min(high, float(step["em"]) + delta)), 2)
    review["items"][index] = {**item, "steps": sorted(steps, key=lambda s: float(s["em"]))}
    save_review(folder, review)
    return _player(request, folder, review, index)


@app.post("/conferir/{name}/trecho/{index}/camera", response_class=HTMLResponse)
def resize_camera(request: Request, name: str, index: int, altura: float = Form(...)):
    """Tamanho da câmera no Short: vale para o vídeo todo e não precisa analisar de novo."""
    folder = folder_of(name)
    review = load_review(folder)
    review["shorts"] = {**(review.get("shorts") or {}), "camera_height": max(25.0, min(55.0, altura))}
    save_review(folder, review)
    save_settings({**load_settings(), "camera_height": review["shorts"]["camera_height"]})
    # Uma foto sai na hora; refazer a prévia de um trecho longo levaria meio minuto a cada ajuste.
    from ..pipeline import video_path
    item = review["items"][index]
    video = video_path(folder)
    look = with_camera(video, review["shorts"])
    shown = max((p for p in camera_timeline(video, item["start"], item["end"], look) if p[2]), key=lambda p: p[1] - p[0],
                default=(0.0, item["end"] - item["start"], None))
    photo = preview_frame(video, item["start"] + (shown[0] + shown[1]) / 2, look,
                          folder / "previas" / "camera.jpg", float(item.get("focus", 0.5)))
    return templates.TemplateResponse(request, "_player.html", {
        **_review_context(folder, review, index), "item": item, "index": index, "photo_url": file_url(folder, photo)})


@app.post("/conferir/{name}/gancho", response_class=HTMLResponse)
def save_hook(name: str, gancho: str = Form("")):
    folder = folder_of(name)
    review = load_review(folder)
    review["hook"] = " ".join(gancho.split())[:60]
    save_review(folder, review)
    return HTMLResponse('<small class="muted">✓ salvo</small>' if review["hook"] else
                        '<small class="muted">Sem gancho neste Short.</small>')


def export_cut(folder: Path, report) -> None:
    """Gera o vídeo de um corte (com o que está ligado na conferência), as capas e o resultado."""
    from ..pipeline import export_plan, make_publication_covers, write_publication
    review = load_review(folder)
    mark = _cut_mark(review)  # antes de exportar: a exportação pode enfeitar os trechos na memória
    items, aspect = kept_items(review), review.get("aspect", "16:9")
    if not items:
        raise RuntimeError("Todos os trechos estão desligados. Ligue pelo menos um.")
    notes: list[str] = []
    step = lambda done, total, text: report(0.85 * done / max(1, total), f"{text}: trecho {min(done + 1, total)} de {total}")
    fade_out = 1.5 if review.get("whole") else (0.4 if aspect == "9:16" else 0.0)
    path = export_plan(folder, items, aspect, review.get("shorts") if aspect == "9:16" else None, notes, step,
                       hook=review.get("hook", "") if aspect == "9:16" else "", fade_out=fade_out,
                       titles=not review.get("estilo"))
    write_publication(folder, review.get("publication") or {}, items, aspect)
    report(0.9, "A IA está escolhendo as capas…")
    asked = logic.asked_info(folder)
    make_publication_covers(folder, review.get("publication") or {}, items, aspect, notes,
                            get_channel(asked.get("canal", ""))["sobre"], str(asked.get("jogo") or ""), textless=bool(review.get("estilo")))
    if aspect == "9:16":  # o jurado assiste ao Short pronto, com o 1º título, e o parecer aparece na tela Pronto
        from ..ai import jury
        report(0.95, "O jurado está assistindo ao Short pronto…")
        titles = publication_parts(review.get("publication") or {}, items, aspect)["titles"]
        said = jury.note(jury.verdict_for(folder, path, (titles or [""])[0]))
        notes += [said] * bool(said)
    report(0.98, "Finalizando…")
    try:  # #65: com que versão e opções este vídeo saiu, para o Aprendizado separar o efeito de cada mudança
        from .. import ficha
        shorts = {**load_settings(), **(review.get("shorts") or {})} if aspect == "9:16" else None
        ficha.save(folder, ficha.build(review, items, shorts, load_covers(folder / "capas"), fade_out))
    except Exception as error:
        notes.append(f"Ficha do vídeo não gravada ({error})")
    old = youtube.read_result(folder)  # gerar de novo não esquece que este vídeo já foi para o YouTube e o TikTok
    kept = {k: old[k] for k in ("youtube", "tiktok") if k == "youtube" and youtube.sent(folder) or k == "tiktok" and tiktok.sent(folder)}
    (folder / "resultado.json").write_text(json.dumps({"video": str(path), "notes": notes, "trechos": mark, **kept},
                                                      ensure_ascii=False), encoding="utf-8")
    log_warnings("gerar vídeo", list(review.get("warnings") or []) + notes, pasta=web_name(folder))


@app.post("/gerar/{name}")
def generate(name: str):
    folder = folder_of(name)

    alone = _will_publish(folder)

    def work(job: jobs.Job) -> str:
        part = jobs.PUBLISH if alone else 1.0
        export_cut(folder, lambda f, t: job.report(part * f, t))
        if alone:
            _publish_alone(folder, lambda f, t: job.report(part + (1 - part) * f, t))
        return f"/pronto/{quote(web_name(folder))}"

    job_id = jobs.start("Gerando e publicando o seu vídeo" if alone else "Gerando o seu vídeo",
                        jobs.EXPORT_AND_UPLOAD_STEPS if alone else jobs.EXPORT_STEPS, work)
    return RedirectResponse(f"/progresso/{job_id}", status_code=303)


# ---------------- Vários Shorts de uma vez ----------------

def _cut_mark(review: dict) -> str:
    """Uma marca do que entra no vídeo: muda quando a pessoa mexe nos trechos depois de gerar."""
    import hashlib
    shape = {"items": kept_items(review), "aspect": review.get("aspect"), "hook": review.get("hook"), "shorts": review.get("shorts")}
    return hashlib.sha1(json.dumps(shape, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def _stale(folder: Path) -> bool:
    """Gerado, mas os trechos mudaram depois (e ainda não foi publicado): precisa gerar de novo."""
    try:
        mark = json.loads((folder / "resultado.json").read_text(encoding="utf-8")).get("trechos")
    except (OSError, ValueError):
        return False
    return bool(mark) and mark != _cut_mark(load_review(folder)) and not youtube.sent(folder)


def _to_generate(folder: Path) -> bool:
    return not (folder / "resultado.json").exists() or _stale(folder)


def _batch_nav(folder: Path) -> dict | None:
    """Para um Short feito em lote: o link do lote, a posição dele e o próximo."""
    try:
        batch = json.loads((folder / "pedido.json").read_text(encoding="utf-8")).get("lote")
    except (OSError, ValueError):
        return None
    if not batch:
        return None
    live = folder.parent.parent
    try:
        folders = _batch(live.name, batch)
    except HTTPException:
        return None
    if folder not in folders:
        return None
    at = folders.index(folder)
    following = folders[(at + 1) % len(folders)] if len(folders) > 1 else None
    link = lambda f: f"/pronto/{quote(web_name(f))}" if (f / "resultado.json").exists() and not _stale(f) else f"/conferir/{quote(web_name(f))}"
    return {"url": f"/lote/{quote(live.name)}/{batch}", "at": at + 1, "total": len(folders),
            "next": link(following) if following else ""}


def _batch(live_name: str, batch: str) -> list[Path]:
    try:
        live = live_dir(live_name)
    except FileNotFoundError:
        raise HTTPException(404, "Live não encontrada.")
    cuts = []
    for asked in sorted((live / "cortes").glob("*/pedido.json")):
        if json.loads(asked.read_text(encoding="utf-8")).get("lote") == batch and (asked.parent / "ia-plan.json").exists():
            cuts.append(asked.parent)
    if not cuts:
        raise HTTPException(404, "Shorts não encontrados.")
    return cuts


@app.get("/lote/{live_name}/{batch}", response_class=HTMLResponse)
def batch_page(request: Request, live_name: str, batch: str):
    cards, folders = [], _batch(live_name, batch)
    channel = _cut_channel(folders[0])
    for folder in folders:
        review = load_review(folder)
        kept = kept_items(review)
        titles = (review.get("publication") or {}).get("titles") or []
        cards.append({"name": web_name(folder), "hook": review.get("hook") or "", "title": titles[0] if titles else "",
                      "time": time_text(total_seconds(kept)), "ready": not _to_generate(folder), "stale": _stale(folder),
                      "sent": youtube.sent(folder),
                      "when": _day_hour(youtube.sent(folder)["agendado"]) if (youtube.sent(folder) or {}).get("agendado") else "", "error": (youtube.read_result(folder).get("youtube") or {}).get("erro"),
                      "chapter": (kept[0].get("chapter") if kept else "") or ""})
    pending = sum(not card["ready"] for card in cards)  # os que faltam gerar e os que mudaram depois
    return page(request, "lote.html", step=2, cards=cards, live_name=live_name, batch=batch, pending=pending,
                yt={"account": youtube.account(channel), "options": youtube.options(channel), "release": youtube.RELEASE,
                    "visibility": youtube.VISIBILITY,
                    "channel": channel, "alone": youtube.publishes_alone(channel)},
                to_send=sum(card["ready"] and not card["sent"] for card in cards))


@app.post("/lote/{live_name}/{batch}/gerar")
def batch_generate(live_name: str, batch: str):
    everyone = _batch(live_name, batch)
    cuts = [folder for folder in everyone if _to_generate(folder)]
    alone = youtube.publishes_alone(_cut_channel(everyone[0]))

    def work(job: jobs.Job) -> str:
        for number, folder in enumerate(cuts, 1):
            low, high = (number - 1) / len(cuts), number / len(cuts)
            part = jobs.PUBLISH if alone else 1.0
            report = lambda f, t: job.report(low + (high - low) * f, f"Short {number} de {len(cuts)} · {t}")
            export_cut(folder, lambda f, t: report(part * f, t))
            if alone:
                _publish_alone(folder, lambda f, t: report(part + (1 - part) * f, t), everyone)
        return f"/lote/{quote(live_name)}/{batch}"

    job_id = jobs.start(f"Gerando {len(cuts)} Shorts", jobs.EXPORT_STEPS, work)
    return RedirectResponse(f"/progresso/{job_id}", status_code=303)


# ---------------- 3. Pronto ----------------

def _covers_context(folder: Path, selected: int | None = None, link=None, action: str = "") -> dict:
    """As capas para a tela. `link` e `action`: onde ficam os arquivos e para onde vão os cliques (a capa de live
    usa os dela; o padrão é a tela Pronto)."""
    link = link or (lambda path: file_url(folder, path))
    data = load_covers(folder / "capas")
    covers = [{**c, "url": link(c["path"])} for c in data["covers"] if Path(c["path"]).exists()]
    if selected is None:
        selected = int(data.get("selected", 1))
    selected = max(1, min(selected, len(covers) or 1))
    try:
        scenes = json.loads((folder / "capas" / "cenas" / "cenas.json").read_text(encoding="utf-8"))
        scenes = [{**s, "url": link(s["path"])} for s in scenes if Path(s["path"]).exists()]
    except (OSError, ValueError):
        scenes = []
    return {"name": web_name(folder), "covers": covers, "selected": selected, "aspect": data.get("aspect", "16:9"),
            "scenes": scenes, "fonts": list(FONTS), "action": action or f"/pronto/{quote(web_name(folder))}/capa"}


@app.get("/pronto/{name}", response_class=HTMLResponse)
def done_page(request: Request, name: str):
    from .. import music
    folder = folder_of(name)
    review = load_review(folder)
    result = json.loads((folder / "resultado.json").read_text(encoding="utf-8"))
    items = kept_items(review)
    context = {**_covers_context(folder), "asked": asked_text(folder), "aspect": review.get("aspect", "16:9")}
    pub = publication_parts(review.get("publication") or {}, items, review.get("aspect", "16:9"))
    return page(request, "pronto.html", step=3, video_url=file_url(folder, result["video"]),
                video_gone=not Path(result["video"]).exists(),
                video_name=Path(result["video"]).name, notes=result.get("notes", []), pub=pub, yt=_youtube_context(folder, pub),
                tt=_tiktok_context(folder, pub), link=_link_status(folder),
                song=music.suggest(review, items), batch_nav=_batch_nav(folder),
                **context)


@app.post("/pronto/{name}/capa", response_class=HTMLResponse)
def cover_action(request: Request, name: str, n: int = Form(1), texto: str | None = Form(None),
                 fonte: str | None = Form(None), cor: str | None = Form(None), lado: str | None = Form(None),
                 mover: int = Form(0), altura: str | None = Form(None), limpa: bool = Form(False),
                 cena: float | None = Form(None)):
    from ..export.covers import LOCK, select_cover
    texto = "" if limpa else texto  # o formulário não manda texto vazio
    folder = folder_of(name)
    covers_dir = folder / "capas"
    with LOCK:  # cliques seguidos: um de cada vez, senão dois gravam o capas.json juntos e ele estraga
        select_cover(covers_dir, n)
        if cena is not None:
            from ..pipeline import video_path
            kept = kept_items(load_review(folder))
            use_scene(covers_dir, n, (kept[-1].get("source") if kept else "") or video_path(folder), cena)
        if any(v is not None for v in (texto, fonte, cor, lado, altura)) or mover:
            restyle_cover(covers_dir, n, text=texto, font=fonte, color=cor, side=lado, level=altura, move=mover)
    return templates.TemplateResponse(request, "_capas.html", _covers_context(folder, n))


# ---------------- Capa de live (zeramento) ----------------

def _live_cover_dir(slug: str) -> Path:
    folder = (logic.OUTPUT_DIR / "capas-de-live" / slug).resolve()
    if folder.parent != (logic.OUTPUT_DIR / "capas-de-live").resolve() or not (folder / "capas" / "capas.json").exists():
        raise HTTPException(404, "Capa não encontrada.")
    return folder


def _live_cover_context(folder: Path, selected: int | None = None) -> dict:
    def link(path) -> str:
        path = Path(path)
        relative = path.resolve().relative_to(folder.resolve()).as_posix()
        return f"/capa-live/{quote(folder.name)}/arquivo/{quote(relative)}?v={int(path.stat().st_mtime)}"
    from ..export import series
    context = _covers_context(folder, selected, link, f"/capa-live/{quote(folder.name)}/capa")
    serie = load_covers(folder / "capas").get("serie") or {}
    game, call = serie.get("jogo", ""), serie.get("chamada", series.CALL)
    found = [p for p in series.parts(logic.OUTPUT_DIR, game, call) if Path(p["capa"]).exists()] if game else []
    context["parts"] = [{"parte": p["parte"], "pasta": p["pasta"].name, "atual": p["pasta"].name == folder.name,
                         "url": f"/capa-live/{quote(p['pasta'].name)}/arquivo/capas/{quote(Path(p['capa']).name)}"
                                f"?v={int(Path(p['capa']).stat().st_mtime)}"} for p in found]
    context["series_game"] = game if call.lower() == series.CALL.lower() else f"{game} · {call}"
    return context


def _live_youtube() -> dict:
    """O canal com YouTube que recebe título e capa da live sozinho (o pacote é guardado pelo Claude ou pela CLI)."""
    from .. import live
    channel = live.channel()
    account = youtube.account(channel)
    return {"canal": channel, "nome": account["nome"] if account else "", "pode": bool(account) and youtube.edits_videos(channel),
            "pacote": live.load(), "aviso": _NOTICE.pop("capa-live", "")}


@app.get("/capa-live/permissao")
def live_cover_permission(request: Request):
    """Pede ao Google a permissão de editar vídeos, para o Pajau pôr título, descrição e capa na live."""
    channel = _live_youtube()["canal"]
    if not youtube.account(channel):
        return RedirectResponse("/capa-live", status_code=303)
    youtube.set_options(channel, live=True)
    back = f"http://127.0.0.1:{request.url.port or 80}/youtube/voltar"
    return RedirectResponse(youtube.login_url(channel, "/capa-live", back), status_code=303)


def _live_cover_screen(request: Request, folder: Path | None):
    from ..export import series
    last = series.last_game()
    return page(request, "capa_live.html", yt_live=_live_youtube(), game=last.get("jogo", ""), part=int(last.get("parte", 0)) + 1,
                japanese=last.get("japones", ""), mode=last.get("modo", ""),
                call=last.get("chamada", series.CALL), english=last.get("ingles", series.ENGLISH),
                **(_live_cover_context(folder) if folder else {"covers": []}))


@app.get("/capa-live", response_class=HTMLResponse)
def live_cover_page(request: Request):
    from ..export import series
    return _live_cover_screen(request, series.latest(logic.OUTPUT_DIR))


@app.get("/capa-live/japones", response_class=HTMLResponse)
def live_cover_japanese(jogo: str = ""):
    """O nome em japonês que já foi usado para este jogo (o campo se preenche ao digitar o jogo)."""
    from ..export import series
    return HTMLResponse(series.known_japanese(jogo) if jogo.strip() else "")


@app.post("/capa-live", response_class=HTMLResponse)
def live_cover_make(request: Request, caminho: str = Form(""), jogo: str = Form(""), parte: int = Form(1),
                    japones: str | None = Form(None), nome_japones: str = Form(""), modo: str = Form(""),
                    chamada: str = Form(""), ingles: str | None = Form(None)):
    from ..export import series
    notes: list[str] = []
    try:
        source, game = clean_path(caminho), jogo.strip()
        if not source or not Path(source).is_file():
            raise RuntimeError("Escolha o vídeo da live.")
        if not game:
            raise RuntimeError("Diga o nome do jogo.")
        japanese = ""
        if japones:
            japanese = nome_japones.strip() or series.known_japanese(game)
            if not japanese:
                japanese, usage = series.japanese_name(game)
                notes.append(f"Nome em japonês pela IA · {usage}")
        folder = series.make(source, game, max(1, parte), japanese, logic.OUTPUT_DIR, notes, modo.strip()[:24],
                             chamada, ingles)
    except Exception as error:  # a tela mostra o motivo; o detalhe vai para o log
        problem("capa-live", error)
        return HTMLResponse(f'<div class="alert alert-warning">Não deu para fazer as capas: {html.escape(str(error))}</div>')
    context = _live_cover_context(folder)
    return templates.TemplateResponse(request, "_capa_live.html", {**context, "notes": notes})


@app.get("/capa-live/{slug}", response_class=HTMLResponse)
def live_cover_part(request: Request, slug: str):
    """Uma parte já feita, para rever, trocar ou baixar a capa."""
    return _live_cover_screen(request, _live_cover_dir(slug))


@app.post("/capa-live/{slug}/capa", response_class=HTMLResponse)
def live_cover_action(request: Request, slug: str, n: int = Form(1), texto: str | None = Form(None),
                      fonte: str | None = Form(None), cor: str | None = Form(None), lado: str | None = Form(None),
                 mover: int = Form(0), altura: str | None = Form(None), limpa: bool = Form(False),
                      cena: float | None = Form(None)):
    from ..export.covers import LOCK, select_cover
    texto = "" if limpa else texto  # o formulário não manda texto vazio
    from ..export.series import video_of
    folder = _live_cover_dir(slug)
    with LOCK:
        select_cover(folder / "capas", n)
        if cena is not None:
            use_scene(folder / "capas", n, video_of(folder), cena)
        if any(v is not None for v in (texto, fonte, cor, lado, altura)) or mover:
            covers = restyle_cover(folder / "capas", n, text=texto, font=fonte, color=cor, side=lado, level=altura,
                                   move=mover)
            if fonte or cor:  # vira o estilo da série: as próximas partes já saem assim
                from ..export.series import remember_style
                serie = load_covers(folder / "capas").get("serie") or {}
                if serie.get("jogo"):
                    remember_style(serie["jogo"], covers[n - 1]["font"], covers[n - 1]["color"], serie.get("chamada"))
    return templates.TemplateResponse(request, "_capa_live.html", _live_cover_context(folder, n))


@app.get("/capa-live/{slug}/arquivo/{path:path}")
def live_cover_file(slug: str, path: str):
    folder = _live_cover_dir(slug)
    target = (folder / path).resolve()
    if folder not in target.parents or not target.is_file():
        raise HTTPException(404)
    return FileResponse(target)


# ---------------- YouTube ----------------

_NOTICE: dict[str, str] = {}  # corte -> aviso para a próxima vez que a tela dele abrir


def same_site(request: Request) -> None:
    """Publicar é para valer: só aceita o clique feito na própria tela do Pajau, não um formulário escondido em outro site."""
    origin = request.headers.get("origin")
    if request.headers.get("sec-fetch-site") in ("cross-site", "same-site") or \
            (origin and origin != f"{request.url.scheme}://{request.headers.get('host')}"):
        raise HTTPException(403, "Esse pedido não veio da tela do Pajau.")


def _cut_channel(folder: Path) -> str:
    """O canal do Pajau escolhido no pedido deste corte."""
    return get_channel(logic.asked_info(folder).get("canal", ""))["id"]


def _will_publish(folder: Path) -> bool:
    return youtube.publishes_alone(_cut_channel(folder)) and not youtube.sent(folder)


def _youtube_context(folder: Path, pub: dict) -> dict:
    key, sent = _cut_channel(folder), youtube.sent(folder)
    draft = youtube.read_result(folder).get("youtube") or {}
    error = _NOTICE.pop(web_name(folder), "") or draft.get("erro", "")
    free, short, suggested = "", load_review(folder).get("aspect") == "9:16", []
    if youtube.account(key):
        from ..realtime import warning
        error = error or warning()
        try:
            free = _day_hour(youtube.next_free(key, short))
        except RuntimeError as full:
            error = error or str(full)
        suggested = youtube.best_hours(get_channel(key).get("desempenho") or [], short)
        suggested = [] if suggested == youtube.options(key)["horarios"] else suggested
    return {"configured": youtube.configured(), "account": youtube.account(key), "channel": get_channel(key), "sent": sent,
            "when": _day_hour(sent["agendado"]) if sent and sent.get("agendado") else "", "free": free, "short": short, "suggested": suggested, "options": youtube.options(key), "playlists": youtube.edits_playlists(key), "visibility": youtube.VISIBILITY, "error": error,
            "title": draft.get("titulo") or (pub["titles"] or [""])[0], "description": draft.get("descricao") or pub["description"],
            "translation": {"titulo": (pub["traducao"]["titles"] or [""])[0], "descricao": pub["traducao"]["description"],
                            **(draft.get("traducao") or {}), "nome": pub["traducao"]["nome"]} if pub["traducao"] else None}


def _tiktok_context(folder: Path, pub: dict) -> dict:
    draft = youtube.read_result(folder).get("youtube") or {}
    title = draft.get("titulo") or (pub["titles"] or [""])[0]
    return {"configured": tiktok.configured(), "account": tiktok.account(), "sent": tiktok.sent(folder),
            "error": _NOTICE.pop("tiktok:" + web_name(folder), "") or (youtube.read_result(folder).get("tiktok") or {}).get("erro", ""),
            "caption": tiktok.caption(title, (load_review(folder).get("publication") or {}).get("hashtags") or [])}


def _day_hour(iso: str) -> str:
    from datetime import datetime
    from ..realtime import real_now
    when = datetime.fromisoformat(iso)
    days = (when.date() - real_now().date()).days
    return f"{'hoje' if days == 0 else 'amanhã' if days == 1 else when.strftime('%d/%m')} às {when:%H:%M}"


def _publish(folder: Path, report, title: str = "", visibility: str = "", publish_at: str = "",
             description: str | None = None, pace: bool = True, translation: dict | None = None,
             by_hand: bool = False) -> None:
    """`by_hand`: a pessoa clicou em publicar neste vídeo, e a escolha dela vale mais que a do jurado.
    `translation`: {"titulo", "descricao"} como a pessoa deixou na tela Pronto. Sem isso, vale a que a IA escreveu."""
    review = load_review(folder)
    aspect = review.get("aspect", "16:9")
    pub = publication_parts(review.get("publication") or {}, kept_items(review), aspect)
    covers = _covers_context(folder)
    cover = Path(covers["covers"][covers["selected"] - 1]["path"]) if covers["covers"] else None
    title, other = title or (pub["titles"] or [""])[0], pub["traducao"]
    if other:
        pair = dict(zip(pub["titles"], other["titles"]))  # título mudado à mão não tem tradução pronta
        translation = {"titulo": pair.get(title, ""), "descricao": other["description"], **(translation or {}), "idioma": other["idioma"]}
    youtube.publish(folder, _cut_channel(folder), title,
                    pub["description"] if description is None else description, aspect == "9:16",
                    (review.get("publication") or {}).get("hashtags") or [], cover, visibility, publish_at, report, pace,
                    choice=(review.get("publication") or {}).get("idioma", "pt"), translation=translation if other else None,
                    by_hand=by_hand)
    _into_playlist(folder, aspect)


def _into_playlist(folder: Path, aspect: str) -> None:
    """Vídeo longo na playlist do jogo, se a pessoa ligou a opção. Se falhar, o vídeo já está publicado e a tela avisa."""
    channel = _cut_channel(folder)
    if aspect == "9:16" or not youtube.options(channel)["playlist"] or not youtube.edits_playlists(channel):
        return
    try:
        asked = logic.asked_info(folder)  # "playlist": a série (ex.: zerando com o Vergil); senão a do jogo
        youtube.add_to_playlist(youtube.sent(folder)["id"], str(asked.get("playlist") or asked.get("jogo") or ""), channel)
        youtube.record(folder, playlist="ok")
    except Exception as error:
        problem("youtube.playlist", error, pasta=folder.name)
        youtube.record(folder, playlist=str(error))


def _link_entries() -> list[dict]:
    """Os cortes publicados, para achar o vídeo completo de cada Short (links.py)."""
    from .. import links
    found = []
    for folder in _published():
        try:
            review = load_review(folder)
            found.append(links.entry(folder, review, kept_items(review), str(logic.asked_info(folder).get("jogo") or ""),
                                     _cut_channel(folder)))
        except (OSError, ValueError, KeyError, TypeError):
            continue  # um corte estragado não esconde os outros
    return found


def _link_status(folder: Path, everyone: list[dict] | None = None) -> dict | None:
    """A ligação deste Short com o vídeo completo, ou None se não é um Short publicado."""
    from .. import links
    if not youtube.sent(folder) or load_review(folder).get("aspect") != "9:16":
        return None
    everyone = _link_entries() if everyone is None else everyone
    short = next((e for e in everyone if e["pasta"] == folder), None)
    if not short:
        return None
    found = links.status(short, everyone)
    if found["longo"]:
        found["quando"] = _day_hour(found["longo"]["quando"].isoformat())
    return found


def _publish_alone(folder: Path, report, batch: list[Path] = ()) -> None:
    """Depois de gerar. Se falhar, o vídeo continua pronto e a tela diz o motivo. Short vai também para o TikTok.
    Short que o jurado reprovou não sai sozinho para lugar nenhum."""
    review = load_review(folder)
    if review.get("aspect") == "9:16" and not youtube.sent(folder):
        from ..ai import jury
        titles = publication_parts(review.get("publication") or {}, kept_items(review), "9:16")["titles"]
        try:
            jury.require(folder, youtube.read_result(folder).get("video", ""), (titles or [""])[0])
        except jury.Refused as refused:
            youtube.note_failure(folder, refused)
            return
    if _tiktok_goes(folder):
        youtube_part, report = report, lambda f, t: youtube_part(f * 0.8, t)
        try:
            _publish_youtube_alone(folder, report, batch)
        finally:
            try:
                tiktok.send(folder, lambda f, t: youtube_part(0.8 + 0.2 * f, t))
            except Exception:
                pass  # o motivo fica anotado e aparece na tela
        return
    _publish_youtube_alone(folder, report, batch)


def _tiktok_goes(folder: Path) -> bool:
    return load_review(folder).get("aspect") == "9:16" and bool(tiktok.account()) and not tiktok.sent(folder)


def _publish_youtube_alone(folder: Path, report, batch: list[Path] = ()) -> None:
    if youtube.sent(folder):
        return
    chosen = youtube.options(_cut_channel(folder))
    visibility = chosen["visibilidade"]
    if len(batch) > 1 and visibility in ("publico", "ja", "fila"):  # não listado e privado vão todos direto
        first = not any(youtube.sent(other) for other in batch)
        now = "ja" if visibility == "ja" else "publico"
        visibility = now if chosen["lancamento"] == "agora" or (chosen["lancamento"] == "primeiro" and first) else "fila"
    try:
        _publish(folder, report, visibility=visibility, pace=chosen["lancamento"] != "agora")
    except Exception as error:
        youtube.note_failure(folder, error)


def _done_url(name: str) -> str:
    return f"/pronto/{quote(web_name(folder_of(name)))}#youtube"


@app.post("/youtube/chave", dependencies=[Depends(same_site)])
async def youtube_key(nome: str = Form(...), arquivo: UploadFile = File(...)):
    url = _done_url(nome)
    try:
        youtube.save_key((await arquivo.read(100_000)).decode("utf-8", "replace"))
    except RuntimeError as error:
        _NOTICE[web_name(folder_of(nome))] = str(error)
    return RedirectResponse(url, status_code=303)


@app.get("/youtube/conectar/{name}")
def youtube_connect(request: Request, name: str):
    url = _done_url(name)
    if not youtube.configured():
        return RedirectResponse(url, status_code=303)
    back = f"http://127.0.0.1:{request.url.port or 80}/youtube/voltar"
    return RedirectResponse(youtube.login_url(_cut_channel(folder_of(name)), url, back), status_code=303)


@app.get("/youtube/voltar")
def youtube_back(code: str = "", state: str = "", error: str = ""):
    back = youtube.login_back(state)
    if back == "/":
        return RedirectResponse("/", status_code=303)
    if back in ("/aprendizado", "/capa-live"):  # veio do botão da tela Aprendizado ou da Capa de live
        try:
            if error or not code:
                raise RuntimeError("Você não deu a permissão no Google, então nada mudou.")
            youtube.finish_login(code, state, get_channel(youtube.login_channel(state))["arroba"])
        except (RuntimeError, httpx.HTTPError) as problem:
            _NOTICE[back.strip("/")] = str(problem)
        return RedirectResponse(back, status_code=303)
    name = unquote(back.split("/pronto/", 1)[1].split("#")[0])
    try:
        if error or not code:
            raise RuntimeError("Você não deu a permissão no Google, então nada foi conectado.")
        youtube.finish_login(code, state, get_channel(_cut_channel(folder_of(name)))["arroba"])
    except (RuntimeError, httpx.HTTPError) as problem:
        _NOTICE[name] = str(problem)
    return RedirectResponse(back, status_code=303)


@app.post("/youtube/desconectar", dependencies=[Depends(same_site)])
def youtube_disconnect(nome: str = Form(...)):
    youtube.disconnect(_cut_channel(folder_of(nome)))
    return RedirectResponse(_done_url(nome), status_code=303)


@app.post("/youtube/sozinho", dependencies=[Depends(same_site)])
def youtube_alone(canal: str = Form(""), sozinho: str = Form("")):
    youtube.set_options(canal, sozinho=sozinho == "on")
    return Response(status_code=204)


@app.post("/youtube/playlist", dependencies=[Depends(same_site)])
def youtube_playlist(nome: str = Form(...), playlist: str = Form("")):
    youtube.set_options(_cut_channel(folder_of(nome)), playlist=playlist == "on")
    return RedirectResponse(_done_url(nome), status_code=303)


@app.post("/youtube/horarios", dependencies=[Depends(same_site)])
def youtube_hours(nome: str = Form(...), horarios: str = Form("")):
    hours = youtube.read_hours(horarios)
    if hours:
        youtube.set_options(_cut_channel(folder_of(nome)), horarios=hours)
    else:
        _NOTICE[web_name(folder_of(nome))] = "Não entendi os horários. Escreva assim: 12:00, 18:00, 21:00."
    return RedirectResponse(_done_url(nome), status_code=303)


# ---------------- Aprendizado: o que o público mostrou ----------------

def _published() -> list[Path]:
    """As pastas dos cortes que já foram para o YouTube, do mais novo para o mais velho."""
    found = [p.parent for p in list(logic.OUTPUT_DIR.glob("*/cortes/*/resultado.json")) + list(logic.OUTPUT_DIR.glob("*/resultado.json"))]
    return sorted((f for f in found if youtube.sent(f)), key=lambda f: (f / "resultado.json").stat().st_mtime, reverse=True)


def _chart(analysis: dict, width: int = 600, height: int = 90) -> dict:
    """A curva de retenção em SVG, com faixas por trecho da edição e os pontos que o público reviu."""
    duration = analysis.get("duracao") or 1
    top = max([1.0] + [w for _, w in analysis.get("curva", [])])
    x = lambda t: round(t / duration * width, 1)
    y = lambda w: round(height - w / top * (height - 4), 1)
    color = lambda s: "#f5c542" if s["tipo"] == "amostra" else "#777" if s["cutscene"] else \
        {"lenta": "#a970ff", "zoom": "#4aa3ff"}.get(s["efeito"], "#2b2f3a")
    return {"w": width, "h": height, "points": " ".join(f"{x(t)},{y(w)}" for t, w in analysis.get("curva", [])),
            "bands": [{"x": x(s["de"]), "w": max(1.0, x(s["ate"]) - x(s["de"])), "cor": color(s),
                       "dica": f"{s['rotulo'] or 'Trecho ' + str(s['indice'] + 1)} · {', '.join(s['marcas'])} · "
                               f"sai {s['perda']:g}× a média"} for s in analysis.get("trechos", [])],
            "dots": [{"x": x(r["em"]), "y": y(min(top, 1.0))} for r in analysis.get("revistos", [])]}


def learned(aspect: str, channel: str) -> str:
    """O que o Aprendizado já sabe deste canal, para a IA (vazio se ainda não tem números)."""
    from .. import learn
    try:
        return learn.context(aspect, channel)
    except (KeyError, TypeError, ValueError) as error:
        problem("aprendizado.contexto", error)
        return ""


@app.get("/aprendizado", response_class=HTMLResponse)
def learning_page(request: Request):
    from .. import learn
    data, published = learn.load(), _published()
    for video in data.get("videos", []):
        video["grafico"] = _chart(video["analise"]) if video["analise"].get("pronto") else None
        video["origem"] = [(learn.SOURCES.get(k, k.lower()), v) for k, v in list(video["analise"].get("origens", {}).items())[:3]]
    missing = sorted({(_cut_channel(f), youtube.account(_cut_channel(f))["nome"]) for f in published
                      if youtube.account(_cut_channel(f)) and not youtube.reads_stats(_cut_channel(f))})
    resumo = learn.summary(data) if data else {}
    for_ai = {name: learn.context(aspect, data=data) for name, aspect in (("Shorts", "9:16"), ("vídeos longos", "16:9"))} if data else {}
    waiting = [v for v in data.get("videos", []) if not int((v["analise"].get("totais") or {}).get("views") or 0)]
    data = {**data, "videos": [v for v in data.get("videos", []) if v not in waiting]} if data else data
    videos = data.get("videos", []) if data else []
    by = {f"{name} por {label}": learn.groups(videos, short, key)
          for short, name in ((True, "Shorts"), (False, "Vídeos longos")) for key, label in (("jogo_nome", "jogo"), ("faixa", "duração"))}
    tests = [{**t, "conselho": learn.advice(t), "resultado": learn.test_result(t, videos)} for t in learn.load_tests()]
    games = sorted({v["perfil"]["jogo_nome"] for v in videos if (v.get("perfil") or {}).get("jogo_nome")})
    return page(request, "aprendizado.html", data=data, published=len(published), missing=missing, enable_api=learn.ENABLE_API,
                by={k: v for k, v in by.items() if v}, tests=tests, games=games, bands=learn.SHORT_LENGTHS + learn.LONG_LENGTHS,
                min_videos=learn.MIN_VIDEOS, goals=_goals(data), resumo=resumo, for_ai=for_ai, waiting=waiting,
                notice=_NOTICE.pop("aprendizado", ""), when=_day_hour_ts(data.get("lido_em")))


def _goals(data: dict) -> list[dict]:
    """Um cartão de meta por canal (#59)."""
    from .. import goal
    found = []
    for key, numbers in ((data or {}).get("metas") or {}).items():
        account = youtube.account(key)
        found.append({**goal.progress(numbers), "canal": (account or {}).get("nome") or get_channel(key)["nome"] or "Seu canal",
                      "erros": numbers.get("erros") or [], "perto": numbers.get("perto") or {}})
    return found


def _day_hour_ts(stamp: float | None) -> str:
    from datetime import datetime
    return _day_hour(datetime.fromtimestamp(stamp).astimezone().isoformat()) if stamp else ""


@app.post("/aprendizado/teste", dependencies=[Depends(same_site)])
def learning_test(pergunta: str = Form(""), formato: str = Form("9:16"), chave: str = Form("jogo"), valor: str = Form(""),
                  apagar: str = Form("")):
    """Cria ou apaga um teste do canal (#58)."""
    from .. import learn
    if apagar:
        learn.drop_test(apagar)
    else:
        try:
            learn.new_test(pergunta, formato == "9:16", chave, valor)
        except ValueError as error:
            _NOTICE["aprendizado"] = str(error)
    return RedirectResponse("/aprendizado#testes", status_code=303)


@app.get("/aprendizado/conectar/{channel}")
def learning_connect(request: Request, channel: str):
    """Pede ao Google a permissão de estatísticas e volta para esta tela."""
    if not youtube.configured():
        return RedirectResponse("/aprendizado", status_code=303)
    back = f"http://127.0.0.1:{request.url.port or 80}/youtube/voltar"
    return RedirectResponse(youtube.login_url(channel, "/aprendizado", back), status_code=303)


@app.post("/aprendizado/ler", dependencies=[Depends(same_site)])
def learning_read():
    from .. import learn, links
    folders = _published()

    def work(job: jobs.Job) -> str:
        try:
            learn.gather(folders, _cut_channel, load_review, kept_items,
                         lambda done, total, text: job.report(done / max(1, total), f"Vídeo {done + 1} de {total} · {text[:50]}"),
                         linked=links.linked(_link_entries()), info_of=logic.asked_info)
        except Exception as error:
            problem("aprendizado", error)
            _NOTICE["aprendizado"] = str(error)
        return "/aprendizado"

    return RedirectResponse(f"/progresso/{jobs.start('Lendo os números do canal', jobs.LEARN_STEPS, work)}", status_code=303)


# ---------------- Meus vídeos: tudo que já foi montado ----------------

@app.get("/videos", response_class=HTMLResponse)
def videos_page(request: Request):
    found = [p.parent for p in list(logic.OUTPUT_DIR.glob("*/cortes/*/resultado.json")) + list(logic.OUTPUT_DIR.glob("*/resultado.json"))]
    cards, everyone = [], _link_entries()
    for folder in sorted(found, key=lambda f: (f / "resultado.json").stat().st_mtime, reverse=True):
        try:
            review, result = load_review(folder), youtube.read_result(folder)
        except (OSError, ValueError):
            continue
        covers = _covers_context(folder)
        sent = youtube.sent(folder) or {}
        titles = (review.get("publication") or {}).get("titles") or []
        cards.append({"name": web_name(folder), "title": sent.get("titulo") or (titles[0] if titles else web_name(folder)),
                      "short": review.get("aspect") == "9:16", "when": _day_hour_ts((folder / "resultado.json").stat().st_mtime),
                      "cover": covers["covers"][covers["selected"] - 1]["url"] if covers["covers"] else "",
                      "youtube": sent.get("url") or (f"https://youtu.be/{sent['id']}" if sent.get("id") else ""),
                      "tiktok": bool(tiktok.sent(folder) or (result.get("youtube") or {}).get("tiktok_manual")),
                      "link": _link_status(folder, everyone),
                      "gone": not Path(result.get("video") or "").exists()})
    return page(request, "videos.html", cards=cards,
                pending=sum(1 for c in cards if c["link"] and c["link"]["estado"] == "falta"))


@app.post("/videos/{name}/ligar", dependencies=[Depends(same_site)])
def video_link(name: str, longo: str = Form(""), feito: str = Form(""), voltar: str = Form("videos")):
    """Escolhe o vídeo completo do Short, marca "já liguei" ou dispensa. Nada é enviado ao YouTube."""
    from .. import links
    folder = folder_of(name)
    if not youtube.sent(folder):
        raise HTTPException(400, "Este Short ainda não foi publicado.")
    links.choose(folder, longo, feito == "on")
    return RedirectResponse(f"/pronto/{quote(web_name(folder))}#ligar" if voltar == "pronto" else "/videos", status_code=303)


@app.post("/videos/{name}/tiktok", dependencies=[Depends(same_site)])
def video_tiktok_mark(name: str):
    """"Já postei no TikTok" (à mão): a limpeza passa a poder apagar este Short."""
    folder = folder_of(name)
    youtube.record(folder, tiktok_manual=not (youtube.read_result(folder).get("youtube") or {}).get("tiktok_manual"))
    return RedirectResponse("/videos", status_code=303)


# ---------------- Liberar espaço ----------------

def _busy() -> bool:
    return any(not job.done and not job.error for job in jobs.JOBS.values())


@app.get("/espaco", response_class=HTMLResponse)
def space_page(request: Request):
    from .. import cleanup
    found = cleanup.plan(logic.OUTPUT_DIR)
    names = [str(v.relative_to(logic.OUTPUT_DIR)) for v in found["videos"]]
    return page(request, "espaco.html", cache=cleanup.gigas(found["cache"]), videos=names,
                videos_size=cleanup.gigas(found["total"] - found["cache"]), total=cleanup.gigas(found["total"]),
                total_bytes=found["total"], busy=_busy(), notice=_NOTICE.pop("espaco", ""))


@app.post("/espaco/limpar", dependencies=[Depends(same_site)])
def space_clean():
    from .. import cleanup
    if not _busy():
        try:
            _NOTICE["espaco"] = f"✅ {cleanup.gigas(cleanup.run(logic.OUTPUT_DIR))} liberados."
        except OSError as error:
            problem("espaco", error)
            _NOTICE["espaco"] = f"⚠️ Não consegui apagar tudo: {error}"
    return RedirectResponse("/espaco", status_code=303)


# ---------------- TikTok (rascunho na caixa de entrada) ----------------

@app.post("/tiktok/chave", dependencies=[Depends(same_site)])
def tiktok_key(nome: str = Form(...), chave: str = Form(""), segredo: str = Form("")):
    try:
        tiktok.save_key(chave, segredo)
    except RuntimeError as problem:
        _NOTICE["tiktok:" + nome] = str(problem)
    return RedirectResponse(_done_url(nome) + "#tiktok", status_code=303)


@app.get("/tiktok/conectar/{name}")
def tiktok_connect(request: Request, name: str):
    url = _done_url(name) + "#tiktok"
    if not tiktok.configured():
        return RedirectResponse(url, status_code=303)
    back = f"http://127.0.0.1:{request.url.port or 80}/tiktok/voltar/"
    return RedirectResponse(tiktok.login_url(url, back), status_code=303)


@app.get("/tiktok/voltar/")
def tiktok_back(code: str = "", state: str = "", error: str = ""):
    back = tiktok.login_back(state)
    if back == "/":
        return RedirectResponse("/", status_code=303)
    name = unquote(back.split("/pronto/", 1)[1].split("#")[0])
    try:
        if error or not code:
            raise RuntimeError("Você não deu a permissão no TikTok, então nada foi conectado.")
        tiktok.finish_login(code, state)
    except (RuntimeError, httpx.HTTPError) as problem:
        _NOTICE["tiktok:" + name] = str(problem)
    return RedirectResponse(back, status_code=303)


@app.post("/tiktok/desconectar", dependencies=[Depends(same_site)])
def tiktok_disconnect(nome: str = Form(...)):
    tiktok.disconnect()
    return RedirectResponse(_done_url(nome) + "#tiktok", status_code=303)


@app.post("/tiktok/enviar/{name}", dependencies=[Depends(same_site)])
def tiktok_send(name: str):
    folder = folder_of(name)

    def work(job: jobs.Job) -> str:
        try:
            tiktok.send(folder, job.report)
        except Exception as error:  # tiktok.send já anotou no registro de erros
            _NOTICE["tiktok:" + web_name(folder)] = str(error)
        return _done_url(name) + "#tiktok"

    return RedirectResponse(f"/progresso/{jobs.start('Mandando para o TikTok', jobs.TIKTOK_STEPS, work)}", status_code=303)


@app.post("/youtube/capa/{name}", dependencies=[Depends(same_site)])
def youtube_cover(name: str, n: int = Form(0)):
    """Troca a capa de um vídeo que já está no YouTube pela capa escolhida agora. Título e texto não mudam."""
    folder = folder_of(name)
    video, covers = youtube.sent(folder), _covers_context(folder, n or None)
    if not video or not covers["covers"]:
        raise HTTPException(400, "Nada para trocar.")
    cover = Path(covers["covers"][covers["selected"] - 1]["path"])
    problem = youtube.set_thumbnail(video["id"], cover, _cut_channel(folder))
    youtube.record(folder, capa=problem.replace("O vídeo foi enviado, mas", "Ainda não deu:") or "trocada")
    return RedirectResponse(_done_url(name), status_code=303)


@app.post("/youtube/publicar/{name}", dependencies=[Depends(same_site)])
def youtube_publish(name: str, titulo: str = Form(""), descricao: str | None = Form(None), visibilidade: str = Form("publico"), agendar: str = Form(""),
                    titulo2: str | None = Form(None), descricao2: str | None = Form(None)):
    from datetime import datetime
    folder, publish_at = folder_of(name), ""
    if visibilidade == "agendar":
        try:
            moment_ = datetime.fromisoformat(agendar).astimezone()
        except ValueError:
            moment_ = None
        from ..realtime import real_now
        if not moment_ or moment_ <= real_now():  # a hora da internet: o relógio do PC pode estar errado
            _NOTICE[web_name(folder)] = "Escolha um dia e uma hora que ainda vão chegar."
            return RedirectResponse(_done_url(name), status_code=303)
        visibilidade, publish_at = "publico", moment_.isoformat()
    elif visibilidade in youtube.VISIBILITY:
        youtube.set_options(_cut_channel(folder), visibilidade=visibilidade)
    else:
        raise HTTPException(400, "Opção desconhecida.")

    def work(job: jobs.Job) -> str:
        try:
            edited = {k: v for k, v in (("titulo", titulo2), ("descricao", descricao2)) if v is not None}
            _publish(folder, job.report, titulo, visibilidade, publish_at, descricao, translation=edited, by_hand=True)
        except Exception as error:
            problem("youtube.publicar", error, pasta=web_name(folder))
            _NOTICE[web_name(folder)] = str(error)
        return _done_url(name)

    return RedirectResponse(f"/progresso/{jobs.start('Publicando no YouTube', jobs.UPLOAD_STEPS, work)}", status_code=303)


@app.post("/lote/{live_name}/{batch}/publicar", dependencies=[Depends(same_site)])
def batch_publish(live_name: str, batch: str, lancamento: str = Form("primeiro")):
    everyone = _batch(live_name, batch)
    youtube.set_options(_cut_channel(everyone[0]), lancamento=lancamento)
    ready = [folder for folder in everyone if not _to_generate(folder) and not youtube.sent(folder)]

    def work(job: jobs.Job) -> str:
        for number, folder in enumerate(ready):
            _publish_alone(folder, lambda f, t: job.report((number + f) / len(ready), f"Short {number + 1} de {len(ready)} · {t}"),
                           everyone)
        return f"/lote/{quote(live_name)}/{batch}"

    return RedirectResponse(f"/progresso/{jobs.start('Publicando no YouTube', jobs.UPLOAD_STEPS, work)}", status_code=303)


# ---------------- Arquivos da análise ----------------

@app.get("/arquivo/{name}/{path:path}")
def project_file(name: str, path: str):
    folder = folder_of(name)
    target = (folder / path).resolve()
    if folder not in target.parents or not target.is_file():
        raise HTTPException(404)
    return FileResponse(target)


def run(host: str = "127.0.0.1", port: int = 7860, open_browser: bool = True) -> None:
    import threading
    import webbrowser

    import uvicorn
    if open_browser:
        threading.Timer(1.5, lambda: webbrowser.open(f"http://{host}:{port}")).start()
    print(f"Pajau aberto em http://{host}:{port}  (Ctrl+C para fechar)")
    uvicorn.run(app, host=host, port=port, log_level="warning")
