"""Câmera inteligente do Short, no PC: a partir das marcas da IA (onde estão o jogador e o alvo em cada foto),
calcula para onde a câmera olha e quanto da cena mostra, andando suave.

- O jogador fica no centro. Com o inimigo longe, a proporção muda: o quadro alarga (fica quase horizontal, até
  OPEN_MAX da largura) em vez de cortar o inimigo, com o fundo desfocado em cima e embaixo. Abre um pouco antes, para
  não perder o começo do golpe, e fecha de novo quando volta a caber.
- Se nem aberto cabe tudo (boss enorme), o jogador fica no quadro, puxado para o lado do inimigo: nunca vira uma
  faixa fina com o jogo inteiro.
- Aproxima na hora de mostrar o personagem: na pose ou provocação (a IA marca "pose") e quando jogador e inimigo estão
  juntos e parados, até encher a tela. Na correria e no golpe largo não aproxima, para não esconder o inimigo. Só fecha
  se o momento durar (HOLD): zoom que entra e sai toda hora cansa.
- Não treme: mudança pequena é ignorada, e a câmera só anda quando precisa.
"""
from __future__ import annotations

# De 20 a 27/12/2026 o zoom ficou travado em 1.0 e a câmera só sabia abrir. Os Shorts de Vergil mais vistos (SafeSaves,
# Vzenro) mostram ~42% da largura na luta e enchem a tela na pose: os números abaixo seguem isso.
MAX_ZOOM = 1.45  # jogador e inimigo juntos e parados: até encher a tela (~31% da largura)
MOVING_ZOOM = 1.0  # em movimento, não aproxima
POSE_MIN = 0.28  # pose ou provocação: o mais perto que chega (mais que isso perde nitidez na gravação 1440p)
POSE_BOTH = 0.34  # na pose, o inimigo só entra junto se couber nisto: senão a câmera abre e fecha no meio dela
OPEN_MAX = 0.7   # abre no máximo 70% da largura: o jogo fica grande, nunca a faixa fina
LOST_OPEN = 0.55  # perdeu o jogador no meio da luta: abre até aqui
BASE_MIN = 0.42  # o recorte de sempre mostra pelo menos isto da largura
TALL = (16 / 9) ** 2  # quanto da altura da gravação aparece para cada fração da largura (16:9 dentro de 9:16)
HOLD = 0.4       # segundos de cada lado que o momento precisa durar para a câmera fechar
STILL_MOVE = 0.03  # o jogador andou menos que isso (fração da tela) em volta da foto: está parado
SMOOTH = 0.5     # segundos de cada lado na média da câmera (com marcas densas, do rastreio)
PAD_X, PAD_Y = 0.04, 0.08   # folga em volta de quem importa (fração da tela)
STILL_X, STILL_Y, STILL_ZOOM = 0.05, 0.04, 0.08  # abaixo disso, a câmera não se mexe


def _target(mark: dict, width: float, most: float = MOVING_ZOOM) -> tuple[float, float, float] | None:
    """Centro (x, y) e quanto da largura da tela mostrar, para uma foto. `width`: o recorte de sempre, em fração da
    tela. Mostra entre width / most e OPEN_MAX. O jogador nunca sai do quadro."""
    player, enemy = mark.get("jogador"), mark.get("alvo")
    if mark.get("pose") and (player or enemy):
        return _pose(player, enemy, width)
    if not player:
        return None
    boxes = [player] + ([enemy] if enemy else [])
    left, right = min(b["x"] for b in boxes), max(b["x"] + b["w"] for b in boxes)
    top, bottom = min(b["y"] for b in boxes), max(b["y"] + b["h"] for b in boxes)
    need_w, need_h = right - left + 2 * PAD_X, bottom - top + 2 * PAD_Y
    if need_w > width:  # não cabem no recorte: a proporção muda até caber (no máximo OPEN_MAX)
        shown = min(OPEN_MAX, need_w)
        center = (left + right) / 2
        if need_w > shown:  # nem aberto cabe: o jogador inteiro no quadro, o resto do espaço para o lado do inimigo
            p_left, p_right = player["x"] - PAD_X, player["x"] + player["w"] + PAD_X
            center = min(max(center, p_right - shown / 2), p_left + shown / 2)
        return center, 0.5, shown
    zoom = max(1.0, min(most, width / need_w, width * TALL / need_h))
    return (left + right) / 2, ((top + bottom) / 2 + 0.5) / 2, width / zoom


def _pose(player: dict | None, enemy: dict | None, width: float) -> tuple[float, float, float]:
    """Pose ou provocação: o personagem grande na tela. O inimigo entra junto se couber de perto; se não
    couber (boss enorme), o quadro fica no jogador, puxado para o lado dele. Só o boss na tela: o quadro é dele."""
    def fit(boxes: list[dict]) -> tuple[float, float, float]:
        left, right = min(b["x"] for b in boxes), max(b["x"] + b["w"] for b in boxes)
        top, bottom = min(b["y"] for b in boxes), max(b["y"] + b["h"] for b in boxes)
        need = max(right - left + 2 * PAD_X, (bottom - top + 2 * PAD_Y) / TALL)
        return (left + right) / 2, (top + bottom) / 2, need

    if player and enemy:
        x, y, need = fit([player, enemy])
        if need <= min(width, POSE_BOTH):
            return x, y, max(POSE_MIN, need)
    x, y, need = fit([player or enemy])
    shown = min(width, max(POSE_MIN, need))
    if player and enemy:
        room = max(0.0, shown / 2 - player["w"] / 2 - PAD_X) / 2  # metade da folga: o jogador não encosta na borda
        x += max(-room, min(room, enemy["x"] + enemy["w"] / 2 - x))
    return x, y, shown


def path(marks: list[dict], width: float) -> list[tuple[float, float, float, float]] | None:
    """[(segundo, centro x, centro y, largura mostrada)] para o trecho, ou None se a IA viu o jogador em menos da
    metade das fotos (aí fica o enquadramento de sempre). `marks`: [{"t", "jogador", "alvo"}], t do início do trecho."""
    marks = sorted(marks, key=lambda m: m["t"])
    width = max(width, BASE_MIN)
    gaps = sorted(b["t"] - a["t"] for a, b in zip(marks, marks[1:]))
    step = max(0.05, gaps[len(gaps) // 2]) if gaps else 1.0
    near, hold = max(1, round(SMOOTH / step)), max(1, round(HOLD / step))  # vizinhos de cada lado
    center = lambda m: m["jogador"]["x"] + m["jogador"]["w"] / 2 if m.get("jogador") else None

    def most(i: int) -> float:  # perto e parado: pode aproximar mais
        around = [c for c in map(center, marks[max(0, i - near): i + near + 1]) if c is not None]
        return MAX_ZOOM if len(around) > 1 and max(around) - min(around) < STILL_MOVE else MOVING_ZOOM

    # Na pose o personagem está parado: perder o rastreio por um instante não é motivo para abrir a câmera.
    found = [(m["t"], None if m.get("incerto") else _target(m, width, most(i)),
              bool(m.get("incerto")) and not m.get("pose")) for i, m in enumerate(marks)]
    if not found or sum(1 for _, aim, lost in found if aim or lost) * 2 < len(found):
        return None
    x, y, shown = next(aim for _, aim, _ in found if aim)
    keys = []
    for t, aim, lost in found:
        if lost:  # o rastreio perdeu o jogador: abre um pouco, sem ir ao máximo por causa de um clarão
            shown, y = max(shown, LOST_OPEN), 0.5
        elif aim:
            if abs(aim[0] - x) > STILL_X * width:
                x = aim[0]
            if abs(aim[2] - shown) > STILL_ZOOM * shown:
                shown = aim[2]
            if abs(aim[1] - y) > STILL_Y:
                y = aim[1]
        keys.append((t, x, y, shown))
    # Abre antes: em cada foto vale a maior abertura dela e das vizinhas, assim o golpe largo já começa enquadrado.
    # Vale também para fechar: só fecha se o momento todo em volta (HOLD) pede perto.
    opened = [max(k[3] for k in keys[max(0, i - hold): i + hold + 1]) for i in range(len(keys))]
    keys = [(t, x, y, max(shown, wide)) for (t, x, y, shown), wide in zip(keys, opened)]
    # Média com os vizinhos: a câmera chega ao novo ponto aos poucos, sem tranco.
    # Com marcas densas, a média olha 0,5 s para a frente também: a câmera chega junto com o golpe, não depois.
    smooth = []
    for i, (t, *_) in enumerate(keys):
        around = keys[max(0, i - near): i + near + 1]
        smooth.append((t, *(sum(k[j] for k in around) / len(around) for j in (1, 2, 3))))
    if near > 1:  # para o FFmpeg, um ponto a cada 0,5 s basta (a curva liga os pontos)
        smooth = smooth[::near] + ([smooth[-1]] if (len(smooth) - 1) % near else [])
    return [(round(t, 2), round(x, 4), round(y, 4), round(w, 4)) for t, x, y, w in smooth]


def opened(keys: list[tuple[float, float, float, float]], width: float, moment: float) -> bool:
    """A câmera está aberta (mostrando mais que o recorte de sempre) neste segundo do trecho?"""
    before = [k for k in keys if k[0] <= moment] or keys[:1]
    after = [k for k in keys if k[0] >= moment] or keys[-1:]
    return max(before[-1][3], after[0][3]) > max(width, BASE_MIN) * (1 + STILL_ZOOM)


def _curve(keys: list[tuple[float, float]]) -> str:
    """Expressão do FFmpeg que vai de um valor ao outro em linha reta (soma, não "se" dentro de "se")."""
    steps = [f"({v1 - v0:.4f})*clip((t-{t0:.2f})/{max(0.01, t1 - t0):.2f},0,1)"
             for (t0, v0), (t1, v1) in zip(keys, keys[1:]) if abs(v1 - v0) > 1e-4]
    return "+".join([f"{keys[0][1]:.4f}", *steps])


def graph(keys: list[tuple[float, float, float, float]], width: int, out_w: int, out_h: int) -> str:
    """Filtro completo ([0:v] -> [v]): o jogo, do tamanho que a câmera pede a cada instante, sobre o próprio vídeo
    desfocado. Mostrando a cena inteira vira uma faixa no meio; aproximado, enche a tela."""
    scale = _curve([(t, out_w / (shown * width)) for t, _, _, shown in keys])
    x, y = _curve([(t, cx) for t, cx, _, _ in keys]), _curve([(t, cy) for t, _, cy, _ in keys])
    return (f"[0:v]split=2[a][b];[b]crop=iw*0.4:ih*0.6,scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
            f"boxblur=10:4,scale={out_w}:{out_h},eq=brightness=-0.3:saturation=0.6,setsar=1[bg];"
            f"[a]scale=w='trunc((iw*({scale})+1)/2)*2':h='trunc((ih*({scale})+1)/2)*2':eval=frame:flags=bicubic,setsar=1[fg];"
            # clip() com o mínimo acima do máximo some com o jogo: menor que a tela, centraliza.
            f"[bg][fg]overlay=x='if(gte(w,W),clip(W/2-({x})*w,W-w,0),(W-w)/2)'"
            f":y='if(gte(h,H),clip(H/2-({y})*h,H-h,0),(H-h)/2)'"
            f":eval=frame:shortest=1[v]")
