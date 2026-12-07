"""Câmera inteligente do Short, no PC: a partir das marcas da IA (onde estão o jogador e o alvo em cada foto),
calcula para onde a câmera olha e quanto da cena mostra, andando suave.

- Abre quando a ação não cabe no recorte (golpe largo, inimigo longe): até a cena inteira, com o fundo desfocado em
  cima e embaixo. Abre um pouco antes, para não perder o começo do golpe, e fecha de novo quando volta a caber.
- Aproxima quando estão perto ou pequenos (até MAX_ZOOM). Se o recorte de sempre já enquadra bem, não mexe.
- Não treme: mudança pequena é ignorada, e a câmera só anda quando precisa.
"""
from __future__ import annotations

MAX_ZOOM = 1.2   # mais que isso perde nitidez e corta o que está no alto (barra do boss)
PAD_X, PAD_Y = 0.04, 0.08   # folga em volta de quem importa (fração da tela)
STILL_X, STILL_ZOOM = 0.05, 0.08  # abaixo disso, a câmera não se mexe


def _target(mark: dict, width: float) -> tuple[float, float, float] | None:
    """Centro (x, y) e quanto da largura da tela mostrar, para uma foto. `width`: o recorte de sempre, em fração da
    tela. Mostra entre width / MAX_ZOOM (aproximado) e 1 (a cena inteira)."""
    player, enemy = mark.get("jogador"), mark.get("alvo")
    if not player:
        return None
    boxes = [player] + ([enemy] if enemy else [])
    left, right = min(b["x"] for b in boxes), max(b["x"] + b["w"] for b in boxes)
    top, bottom = min(b["y"] for b in boxes), max(b["y"] + b["h"] for b in boxes)
    need_w, need_h = right - left + 2 * PAD_X, bottom - top + 2 * PAD_Y
    if need_w > width:  # não cabem no recorte: abre até caber (no máximo, a cena inteira)
        return (left + right) / 2, 0.5, min(1.0, need_w)
    zoom = max(1.0, min(MAX_ZOOM, width / need_w, 1 / need_h))
    return (left + right) / 2, ((top + bottom) / 2 + 0.5) / 2, width / zoom


def path(marks: list[dict], width: float) -> list[tuple[float, float, float, float]] | None:
    """[(segundo, centro x, centro y, largura mostrada)] para o trecho, ou None se a IA viu o jogador em menos da
    metade das fotos (aí fica o enquadramento de sempre). `marks`: [{"t", "jogador", "alvo"}], t do início do trecho."""
    found = [(m["t"], _target(m, width)) for m in sorted(marks, key=lambda m: m["t"])]
    if not found or sum(1 for _, aim in found if aim) * 2 < len(found):
        return None
    x, y, shown = next(aim for _, aim in found if aim)
    keys = []
    for t, aim in found:
        if aim:
            if abs(aim[0] - x) > STILL_X * width:
                x = aim[0]
            if abs(aim[2] - shown) > STILL_ZOOM * shown:
                shown = aim[2]
            y = aim[1] if shown < width else 0.5
        keys.append((t, x, y, shown))
    # Abre antes: em cada foto vale a maior abertura dela e das vizinhas, assim o golpe largo já começa enquadrado.
    opened = [max(k[3] for k in keys[max(0, i - 1): i + 2]) for i in range(len(keys))]
    keys = [(t, x, y, max(shown, wide)) for (t, x, y, shown), wide in zip(keys, opened)]
    # Média com os vizinhos: a câmera chega ao novo ponto aos poucos, sem tranco.
    smooth = []
    for i, (t, *_) in enumerate(keys):
        near = keys[max(0, i - 1): i + 2]
        smooth.append((t, *(sum(k[j] for k in near) / len(near) for j in (1, 2, 3))))
    return [(round(t, 2), round(x, 4), round(y, 4), round(w, 4)) for t, x, y, w in smooth]


def opened(keys: list[tuple[float, float, float, float]], width: float, moment: float) -> bool:
    """A câmera está aberta (mostrando mais que o recorte de sempre) neste segundo do trecho?"""
    before = [k for k in keys if k[0] <= moment] or keys[:1]
    after = [k for k in keys if k[0] >= moment] or keys[-1:]
    return max(before[-1][3], after[0][3]) > width * (1 + STILL_ZOOM)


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
    return (f"[0:v]split=2[a][b];[b]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
            f"boxblur=8:4,scale={out_w}:{out_h},eq=brightness=-0.12,setsar=1[bg];"
            f"[a]scale=w='trunc((iw*({scale})+1)/2)*2':h='trunc((ih*({scale})+1)/2)*2':eval=frame:flags=bicubic,setsar=1[fg];"
            # clip() com o mínimo acima do máximo some com o jogo: menor que a tela, centraliza.
            f"[bg][fg]overlay=x='if(gte(w,W),clip(W/2-({x})*w,W-w,0),(W-w)/2)'"
            f":y='if(gte(h,H),clip(H/2-({y})*h,H-h,0),(H-h)/2)'"
            f":eval=frame:shortest=1[v]")
