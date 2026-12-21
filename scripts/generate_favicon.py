#!/usr/bin/env python3
"""Генератор static/favicon.ico для MIKOcfg.

Инструмент разработчика (в runtime не используется): требует Pillow.
Рисует фирменный знак MIKOcfg — лаймовый скруглённый квадрат с тёмной
линией маршрута и тремя узлами — и сохраняет многоразмерный ICO.

Запуск из корня репозитория:
    python scripts/generate_favicon.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "static" / "favicon.ico"

MASTER = 1024                 # рисуем крупно, затем уменьшаем с LANCZOS
SYMBOL_COLOR = (16, 26, 6, 255)
SCALE = MASTER * 0.031
CENTER = (17.15, 15.8)        # центр знака в координатах исходного SVG (viewBox 32)


def _p(x: float, y: float) -> tuple[float, float]:
    """Координаты SVG (viewBox 32) → координаты мастер-холста."""
    return (
        MASTER / 2 + (x - CENTER[0]) * SCALE,
        MASTER / 2 + (y - CENTER[1]) * SCALE,
    )


def _cubic(p0, p1, p2, p3, steps: int = 28):
    points = []
    for i in range(1, steps + 1):
        t = i / steps
        u = 1 - t
        points.append((
            u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
            u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1],
        ))
    return points


def render_master() -> Image.Image:
    # Фон: фирменный лаймовый градиент и скруглённая маска.
    gray = Image.linear_gradient("L").resize((MASTER, MASTER), Image.Resampling.BICUBIC)
    gradient = ImageOps.colorize(
        gray,
        black=(232, 255, 164),
        white=(128, 203, 35),
        mid=(193, 240, 75),
        midpoint=148,
    ).convert("RGBA")
    pad = round(MASTER * 0.05)
    radius = round(MASTER * 0.235)
    mask = Image.new("L", (MASTER, MASTER), 0)
    ImageDraw.Draw(mask).rounded_rectangle((pad, pad, MASTER - pad, MASTER - pad), radius=radius, fill=255)
    canvas = Image.new("RGBA", (MASTER, MASTER), (0, 0, 0, 0))
    canvas.paste(gradient, (0, 0), mask)

    draw = ImageDraw.Draw(canvas)
    stroke = max(1, round(2.7 * SCALE))

    def line(points, width: int = stroke):
        draw.line([_p(x, y) for x, y in points], fill=SYMBOL_COLOR, width=width, joint="curve")

    def dot(x: float, y: float, r: float):
        px, py = _p(x, y)
        rr = r * SCALE
        draw.ellipse((px - rr, py - rr, px + rr, py + rr), fill=SYMBOL_COLOR)

    # Вертикальная «магистраль» маршрута (под узлами, чтобы концы были скруглены).
    line([(8.0, 7.8), (8.0, 24.8)])
    dot(8.0, 24.8, 1.35)

    # Ветвь-петля из фирменного SVG: M8 16 c0-4.2 3.8-6.4 8.4-6.4 h3.1 c4 0 6.2 2.7 6.2 6.4 s-2.2 6.4 -6.2 6.4 h-3.5
    branch = [(8.0, 16.0)]
    branch += _cubic((8.0, 16.0), (8.0, 11.8), (11.8, 9.6), (16.4, 9.6))
    branch += [(19.5, 9.6)]
    branch += _cubic((19.5, 9.6), (23.5, 9.6), (25.7, 12.3), (25.7, 16.0))
    branch += _cubic((25.7, 16.0), (25.7, 19.7), (23.5, 22.4), (19.5, 22.4))
    branch += [(16.0, 22.4)]
    line(branch)

    # Три узла маршрута из логотипа (чуть крупнее для читаемости в 16×16).
    dot(8.0, 7.8, 2.35)
    dot(26.1, 16.0, 2.55)
    dot(16.0, 22.4, 1.95)
    return canvas


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    master = render_master()
    base = master.resize((256, 256), Image.Resampling.LANCZOS)
    sizes = [(16, 16), (32, 32), (48, 48), (64, 64)]
    base.save(OUT, format="ICO", sizes=sizes)
    print(f"Saved {OUT} ({OUT.stat().st_size} bytes) with sizes: {', '.join(f'{w}x{h}' for w, h in sizes)}")


if __name__ == "__main__":
    main()
