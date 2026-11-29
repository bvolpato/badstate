#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["fonttools[woff]>=4.50"]
# ///
"""Draw the logo files. Run `uv run brand/build.py`.

The mark is the letter b as a state graph. The stem and the bowl are good states. The last state is
bad, and a run leads to it. The word is set in CMU Serif and stored as outlines.
"""

import math
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

HERE = Path(__file__).parent
FONT = HERE.parent / "web/node_modules/computer-modern/fonts/cmu-serif-700-roman.woff2"
INK, PAPER, BAD = "#0b1731", "#fff3d8", "#ff5a38"
CENTER, RADIUS, STEM_TOP = (33.5, 38.0), 17.5, 7.5


def vertex(degrees: float) -> tuple[float, float]:
    angle = math.radians(degrees)
    return (
        round(CENTER[0] + RADIUS * math.cos(angle), 2),
        round(CENTER[1] + RADIUS * math.sin(angle), 2),
    )


def line(a, b, color, width):
    return (
        f'<path d="M{a[0]} {a[1]}L{b[0]} {b[1]}" stroke="{color}" stroke-width="{width}" '
        'stroke-linecap="round"/>'
    )


def dot(point, radius, color):
    return f'<circle cx="{point[0]}" cy="{point[1]}" r="{radius}" fill="{color}"/>'


def mark(ink: str, small: bool = False) -> str:
    top, upper, lower, low, join, shoulder = (vertex(a) for a in (-90, -30, 30, 90, 150, 210))
    stem = (shoulder[0], STEM_TOP)
    width, radius, bad = (5.4, 5.6, 9.6) if small else (3.5, 4.9, 8.6)
    good = [
        (stem, shoulder),
        (shoulder, join),
        (join, low),
        (low, lower),
        (shoulder, top),
        (top, upper),
    ]
    parts = [line(a, b, ink, width) for a, b in good]
    parts.append(line(lower, upper, BAD, width))
    nodes = [stem, shoulder, join, low, lower, top]
    if not small:
        parts += [dot(point, radius, ink) for point in nodes]
    else:
        parts += [dot(point, radius, ink) for point in (stem, join, lower, top)]
    parts.append(dot(upper, bad, BAD))
    if not small:
        d = 2.9
        for a, b in (((-d, -d), (d, d)), ((d, -d), (-d, d))):
            start, end = (upper[0] + a[0], upper[1] + a[1]), (upper[0] + b[0], upper[1] + b[1])
            parts.append(line(start, end, "#fff", 2.4))
    return "".join(parts)


def svg(body: str, width: float, height: float, title: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:g} {height:g}" role="img" '
        f'aria-label="{title}" fill="none">{body}</svg>\n'
    )


def word(text: str, size: float, x: float, baseline: float, color: str) -> tuple[str, float]:
    font = TTFont(FONT)
    glyphs, names = font.getGlyphSet(), font.getBestCmap()
    scale = size / font["head"].unitsPerEm
    paths = []
    for letter in text:
        glyph = glyphs[names[ord(letter)]]
        pen = SVGPathPen(glyphs, ntos=lambda value: f"{value:.2f}".rstrip("0").rstrip("."))
        glyph.draw(TransformPen(pen, (scale, 0, 0, -scale, x, baseline)))
        paths.append(pen.getCommands())
        x += glyph.width * scale
    return f'<path d="{"".join(paths)}" fill="{color}"/>', x


def main() -> None:
    for name, ink in (("", INK), ("-dark", PAPER)):
        (HERE / f"mark{name}.svg").write_text(svg(mark(ink), 64, 64, "badstate"))
        text, right = word("badstate", 46, 65, 48.5, ink)
        logo = svg(mark(ink) + text, round(right + 4), 64, "badstate")
        (HERE / f"logo{name}.svg").write_text(logo)
    # The tile keeps the favicon readable on every browser theme.
    body = mark(INK, small=True)
    tile = f'<rect width="64" height="64" rx="13" fill="#f6f8f9"/>{body}'
    (HERE / "favicon.svg").write_text(svg(tile, 64, 64, "badstate"))
    print("\n".join(sorted(path.name for path in HERE.glob("*.svg"))))


if __name__ == "__main__":
    main()
