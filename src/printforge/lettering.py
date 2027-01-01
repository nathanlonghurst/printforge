"""Checks on text(): is the font really installed, and do the letters stay on
the part they belong to?

Both read OpenSCAD's own .csg export: the model as a plain tree, with every
loop, variable and module already worked out, so nothing has to be guessed
from the source."""

from __future__ import annotations

import functools
import json
import re
from dataclasses import dataclass

from . import openscad
from .stl import _triangles

GENERIC = {"", "sans", "sansserif", "serif", "monospace"}
MAX_TEXTS = 12  # checked for running off their part
MAX_CSG = 4_000_000
STRING = r'"((?:[^"\\]|\\.)*)"'
MATRIX_RE = re.compile(r"multmatrix\((\[\[.*?\]\])\)")
NUMBER = r"(-?[\d.]+(?:e[-+]?\d+)?)"
# These only move or combine their children, so letters under them stay letters.
PLAIN = {"group", "union", "difference", "intersection", "color", "render", "multmatrix", "linear_extrude", "offset"}
IDENTITY = [[float(i == j) for j in range(4)] for i in range(4)]
PROBE = "PRINTFORGE_FONT"


@dataclass
class Text:
    line: int  # in the .csg
    call: str
    words: str
    font: str
    inner: list | None = None  # places the flat letters
    outer: list | None = None  # places the extruded letters; None: not plain extruded letters
    z0: float = 0.0
    z1: float = 0.0


def _times(a: list, b: list) -> list:
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def _apply(m: list, p: tuple) -> tuple:
    return tuple(r[0] * p[0] + r[1] * p[1] + r[2] * p[2] + r[3] for r in m[:3])


def _inverse(m: list) -> list | None:
    (a, b, c, x), (d, e, f, y), (g, h, i, z) = m[:3]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-9:
        return None
    r = [
        [(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det],
        [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det],
        [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det],
    ]
    return [[*row, -(row[0] * x + row[1] * y + row[2] * z)] for row in r] + [[0.0, 0.0, 0.0, 1.0]]


def _trace(text: Text, parents: list[str]) -> None:
    """Follow the tree down to the letters and note how they are placed."""
    inner, outer, extruded = IDENTITY, IDENTITY, False
    for node in parents:
        name = node.split("(", 1)[0].strip("%#!* ")
        if name not in PLAIN:
            return
        if name == "multmatrix" and (m := MATRIX_RE.search(node)):
            matrix = json.loads(m.group(1))
            if extruded:
                inner = _times(inner, matrix)
            else:
                outer = _times(outer, matrix)
        elif name == "offset":
            grow = re.search(rf"\b(?:r|delta) = {NUMBER}", node)
            if not grow or float(grow.group(1)) > 1:  # wide enough to be a backing plate, not letters
                return
        elif name == "linear_extrude":
            height = re.search(rf"\bheight = {NUMBER}", node)
            # OpenSCAD 2021 writes these out even when they do nothing
            shaped = re.search(r"\btwist = (?!0[,)])|\bscale = (?!\[1, 1\]|1[,)])", node)
            if extruded or not height or shaped:
                return
            extruded = True
            h = float(height.group(1))
            text.z0, text.z1 = (-h / 2, h / 2) if "center = true" in node else (0.0, h)
    if extruded:
        text.inner, text.outer = inner, outer


def find(csg: str) -> list[Text]:
    out, parents = [], []
    for number, raw in enumerate(csg.splitlines()):
        line = raw.strip()
        if line.startswith("}"):
            if parents:
                parents.pop()
        elif line.endswith("{"):
            parents.append(line)
        elif line.startswith("text("):
            words = re.search(rf"\btext = {STRING}", line)
            font = re.search(rf"\bfont = {STRING}", line)
            text = Text(number, line, words.group(1) if words else "", font.group(1) if font else "")
            if text.words.strip():
                try:
                    _trace(text, parents)
                except (ValueError, IndexError):
                    pass  # an odd matrix only costs the off-the-plate check
                out.append(text)
    return out


# ---- fonts ---------------------------------------------------------------


def _plain(name: str) -> str:
    return re.sub(r"[\s_-]", "", name).lower()


@functools.lru_cache(maxsize=256)
def _resolve(font: str) -> tuple[str, str]:
    """(family, style) OpenSCAD really uses. Raises LookupError if it can't say."""
    source = f'f = fontmetrics(font = "{font}").font;\necho("{PROBE}", f.family, f.style);\ncube(1);'
    try:
        said = openscad.build(source, "stl", timeout=20).stderr
    except openscad.BuildError as exc:
        raise LookupError(font) from exc
    m = re.search(rf'ECHO: "{PROBE}", {STRING}, {STRING}', said)
    if not m:  # OpenSCAD 2021.01 has no fontmetrics()
        raise LookupError(font)
    return m.group(1), m.group(2)


def font_problems(texts: list[Text]) -> tuple[list[str], list[str]]:
    """(problems, hints). OpenSCAD swaps in another font without saying so."""
    problems, hints = [], []
    for font in dict.fromkeys(t.font for t in texts):
        family, _, rest = font.partition(":")
        if _plain(family) in GENERIC and not rest:
            continue
        try:
            got, style = _resolve(font)
        except LookupError:
            continue
        if _plain(family) not in GENERIC and not any(_plain(got).startswith(_plain(f)) for f in family.split(",") if f.strip()):
            _resolve.cache_clear()  # the user may install it and try again
            problems.append(
                f'The font "{family}" is not installed on this computer. OpenSCAD would print the text in "{got}" instead. '
                'Leave out `font=`, use "Liberation Sans" (it comes with OpenSCAD), or ask the user to install the font.'
            )
        elif (wanted := re.search(r"style=([^:]+)", rest)) and _plain(wanted.group(1)) != _plain(style):
            hints.append(f'The font "{family}" has no style "{wanted.group(1).strip()}" here, so the text uses "{style}".')
    return problems, hints


# ---- letters running off their part --------------------------------------


def samples(triangles: list, count: int) -> list[tuple[float, float, float]]:
    """(x, y, area) points spread evenly over flat triangles."""
    def area(t):
        (ax, ay), (bx, by), (cx, cy) = t
        return abs((bx - ax) * (cy - ay) - (cx - ax) * (by - ay)) / 2

    sized = [(area(t), t) for t in triangles]
    limit = max(sum(a for a, _ in sized) / max(count, 1), 1e-9)
    out = []
    while sized:
        a, (p, q, r) = sized.pop()
        if a <= limit:
            if a > 0:
                out.append(((p[0] + q[0] + r[0]) / 3, (p[1] + q[1] + r[1]) / 3, a))
            continue
        # halve the longest side, so slivers become compact too
        sides = [((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2, p, q, r), ((q[0] - r[0]) ** 2 + (q[1] - r[1]) ** 2, q, r, p),
                 ((r[0] - p[0]) ** 2 + (r[1] - p[1]) ** 2, r, p, q)]
        _, a1, b1, c1 = max(sides)
        mid = ((a1[0] + b1[0]) / 2, (a1[1] + b1[1]) / 2)
        sized += [(a / 2, (a1, mid, c1)), (a / 2, (mid, b1, c1))]
    return out


def _holds(x: float, y: float, near: list, z0: float, z1: float) -> bool:
    """Is there any of the part within reach of this spot of a letter?"""
    above = 0
    for (ax, ay, az), (bx, by, bz), (cx, cy, cz) in near:
        ab = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
        bc = (cx - bx) * (y - by) - (cy - by) * (x - bx)
        ca = (ax - cx) * (y - cy) - (ay - cy) * (x - cx)
        if not ((ab > 0) == (bc > 0) == (ca > 0)) or not (total := ab + bc + ca):
            continue
        z = (bc * az + ca * bz + ab * cz) / total
        if z0 - 0.3 <= z <= z1 + 0.3:
            return True
        above += z > z1
    return above % 2 == 1


def off_the_part(csg: str, texts: list[Text]) -> list[str]:
    """Hints about letters that hang past the edge of what they sit on."""
    texts = [t for t in texts if t.outer][:MAX_TEXTS]
    if not texts:
        return []
    lines = csg.splitlines()
    for t in texts:
        lines[t.line] = "group();"
    letters = "\n".join(f"translate([0, 0, {10 * i}]) linear_extrude(1) {t.call}" for i, t in enumerate(texts))
    try:
        rest = list(_triangles(openscad.build("\n".join(lines), "stl").data))
        shapes = list(_triangles(openscad.build(letters, "stl").data))
    except openscad.BuildError:
        return []  # the whole model is letters
    hints = []
    for i, t in enumerate(texts):
        flat = [[_apply(t.inner, (*p[:2], 0))[:2] for p in tri] for tri in shapes if all(abs(p[2] - 10 * i) < 0.01 for p in tri)]
        back = _inverse(t.outer)
        if not flat or not back:
            continue
        xs, ys = [p[0] for tri in flat for p in tri], [p[1] for tri in flat for p in tri]
        near = [
            tri for raw in rest
            if min((tri := [_apply(back, p) for p in raw])[k][0] for k in range(3)) <= max(xs) and max(p[0] for p in tri) >= min(xs)
            and min(p[1] for p in tri) <= max(ys) and max(p[1] for p in tri) >= min(ys)
        ]
        points = samples(flat, min(250, 1_500_000 // max(len(near), 1)))
        off = [p for p in points if not _holds(p[0], p[1], near, t.z0, t.z1)]
        total = sum(p[2] for p in points)
        share = sum(p[2] for p in off) / total if total else 0
        # Nearly all of it off: letters standing by themselves, which is a choice.
        if not 0.02 < share < 0.8:
            continue
        world = [_apply(t.outer, (x, y, t.z0)) for x, y, _ in off]
        spans = [(min(p[k] for p in world), max(p[k] for p in world)) for k in range(3)]
        where = ", ".join(f"{'xyz'[k]} {lo:.0f} to {hi:.0f}" for k, (lo, hi) in enumerate(spans) if hi - lo > 0.5)
        hints.append(
            f'The text "{t.words}" runs off the part it sits on: about {max(round(share * 100), 1)}% of the letters have nothing '
            f"behind them ({where} mm). Make the text smaller or the part bigger, unless that is on purpose."
        )
    return hints
