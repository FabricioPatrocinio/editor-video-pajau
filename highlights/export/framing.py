"""Câmera inteligente do Short, no PC: a partir das marcas da IA (onde estão o jogador e o alvo em cada foto),
calcula para onde o recorte vertical olha e quanto aproxima, andando suave.

- Mantém os dois no quadro, com folga. Se não couberem juntos, o jogador fica inteiro e o recorte puxa para o alvo.
- Aproxima quando estão perto ou pequenos (até MAX_ZOOM) e abre quando se afastam. Na altura, fica a meio caminho
  entre eles e o meio da tela, para não perder a barra do boss.
- Não treme: mudança pequena é ignorada, e o recorte só anda quando precisa.
"""
from __future__ import annotations

MAX_ZOOM = 1.2   # mais que isso perde nitidez e corta o que está no alto (barra do boss)
PAD_X, PAD_Y = 0.04, 0.08   # folga em volta de quem importa (fração da tela)
STILL_X, STILL_ZOOM = 0.05, 0.08  # abaixo disso, o recorte não se mexe


def _target(mark: dict, width: float) -> tuple[float, float, float] | None:
    """Centro (x, y) e zoom ideais para uma foto. `width`: largura do recorte sem zoom, em fração da tela."""
    player, enemy = mark.get("jogador"), mark.get("alvo")
    if not player:
        return None
    boxes = [player] + ([enemy] if enemy else [])
    left, right = min(b["x"] for b in boxes), max(b["x"] + b["w"] for b in boxes)
    top, bottom = min(b["y"] for b in boxes), max(b["y"] + b["h"] for b in boxes)
    need_w, need_h = right - left + 2 * PAD_X, bottom - top + 2 * PAD_Y
    if need_w > width:  # não cabem os dois: o jogador inteiro, o mais perto possível do alvo
        side = width / 2 - player["w"] / 2 - PAD_X
        middle = player["x"] + player["w"] / 2
        center = min(middle + max(0.0, side), max(middle - max(0.0, side), (left + right) / 2))
        return center, (top + bottom) / 2, 1.0
    zoom = max(1.0, min(MAX_ZOOM, width / need_w, 1 / need_h))
    return (left + right) / 2, ((top + bottom) / 2 + 0.5) / 2, zoom


def path(marks: list[dict], width: float) -> list[tuple[float, float, float, float]] | None:
    """[(segundo, centro x, centro y, zoom)] para o trecho, ou None se a IA viu o jogador em menos da metade das fotos
    (aí fica o enquadramento de sempre). `marks`: [{"t", "jogador", "alvo"}], t contado do início do trecho."""
    found = [(m["t"], _target(m, width)) for m in sorted(marks, key=lambda m: m["t"])]
    if not found or sum(1 for _, aim in found if aim) * 2 < len(found):
        return None
    first = next(aim for _, aim in found if aim)
    x, y, zoom = first
    keys = []
    for t, aim in found:
        if aim:
            if abs(aim[0] - x) > STILL_X * width:
                x = aim[0]
            if abs(aim[2] - zoom) > STILL_ZOOM:
                zoom = aim[2]
            if zoom > 1.0:
                y = aim[1]
        keys.append((t, x, y, zoom))
    # Média com os vizinhos: a câmera chega ao novo ponto aos poucos, sem tranco.
    smooth = []
    for i, (t, *_) in enumerate(keys):
        near = keys[max(0, i - 1): i + 2]
        smooth.append((t, *(sum(k[j] for k in near) / len(near) for j in (1, 2, 3))))
    return [(round(t, 2), round(x, 4), round(y, 4), round(z, 3)) for t, x, y, z in smooth]


def _curve(keys: list[tuple[float, float]]) -> str:
    """Expressão do FFmpeg que vai de um valor ao outro em linha reta (soma, não "se" dentro de "se")."""
    steps = [f"({v1 - v0:.4f})*clip((t-{t0:.2f})/{max(0.01, t1 - t0):.2f},0,1)"
             for (t0, v0), (t1, v1) in zip(keys, keys[1:]) if abs(v1 - v0) > 1e-4]
    return "+".join([f"{keys[0][1]:.4f}", *steps])


def crop_filter(keys: list[tuple[float, float, float, float]], crop_w: int, height: int) -> str:
    """Zoom e recorte (crop_w x height) que acompanham as marcas. Sem zoom no trecho todo, só recorta."""
    x = _curve([(t, cx) for t, cx, _, _ in keys])
    zooms = [(t, z) for t, _, _, z in keys]
    if all(z <= 1.001 for _, z in zooms):
        return f"crop={crop_w}:{height}:x='clip(({x})*iw-{crop_w / 2:.1f},0,iw-{crop_w})':y=0"
    z, y = _curve(zooms), _curve([(t, cy) for t, _, cy, _ in keys])
    return (f"scale=w='trunc(iw*({z})/2)*2':h='trunc(ih*({z})/2)*2':eval=frame:flags=bicubic,"
            f"crop={crop_w}:{height}:x='clip(({x})*iw-{crop_w / 2:.1f},0,iw-{crop_w})'"
            f":y='clip(({y})*ih-{height / 2:.1f},0,ih-{height})'")
