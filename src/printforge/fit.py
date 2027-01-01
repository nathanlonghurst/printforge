"""Do two placed prints collide, and if not, how much room is there?

OpenSCAD does the geometry. The second print is nudged a little further each
way, and all the overlaps are computed in one run, side by side; the first
nudge that overlaps is the gap in that direction."""

from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations

from . import colormesh, openscad, space
from .stl import _triangles

REACH = 5.0  # mm: gaps are measured up to this
STEPS = (0.01, 0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.75, 1, 1.5, 2, 3, 4, REACH)
WAYS = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}
NUDGE = 0.003  # mm
EXTRA_TIME = 20  # seconds: OpenSCAD 2021 can take minutes over what a recent one does in one
MAX_PAIRS = 12
MAX_PLACES = 5  # overlaps listed for a pair


def _stl(parts: list[colormesh.Part]) -> bytes:
    """Text STL on a 0.0001 mm grid, so faces that touch are exactly level."""
    out = ["solid a"]
    for part in parts:
        for t in part.triangles:
            corners = [tuple(round(c, 4) + 0.0 for c in p) for p in t]
            if len(set(corners)) == 3:
                out += ["facet normal 0 0 0", "outer loop", *(f"vertex {x} {y} {z}" for x, y, z in corners), "endloop", "endfacet"]
    return "\n".join([*out, "endsolid a", ""]).encode()


def _overlaps(files: dict, moves: list[tuple], apart: float, timeout: float = openscad.DEFAULT_TIMEOUT) -> list[list]:
    """For each move, the solid pieces where the prints overlap. Many moves are done
    in one run, laid out on a grid with `apart` mm between them."""
    side = math.ceil(len(moves) ** (1 / 3) - 1e-9)
    spots = [(i % side, i // side % side, i // side // side) for i in range(len(moves))]
    calls = "\n".join(f"t([{a}, {b}, {c}], [{x}, {y}, {z}]);" for (a, b, c), (x, y, z) in zip(spots, moves))
    source = (
        f"module t(spot, d) translate(spot * {apart}) intersection() "
        f'{{ import("a.stl"); translate(d) import("b.stl"); }}\n{calls}\n'
    )
    out: list[list] = [[] for _ in moves]
    try:
        data = openscad.build(source, "stl", files=files, binary=True, timeout=timeout).data
    except openscad.BuildError as exc:
        if "top level object is empty" in exc.stderr:
            return out
        raise
    where = {spot: i for i, spot in enumerate(spots)}
    for piece in _pieces(list(_triangles(data))):
        if _is_solid(piece):
            spot = tuple(round(c / apart) for c in piece[0][0]) if len(moves) > 1 else (0, 0, 0)
            if spot in where:
                out[where[spot]].append(piece)
    return out


def _pieces(triangles: list) -> list[list]:
    parent: dict = {}

    def find(v):
        while parent[v] != v:
            parent[v] = v = parent[parent[v]]
        return v

    for t in triangles:
        for v in t:
            parent.setdefault(v, v)
        for v in t[1:]:
            parent[find(v)] = find(t[0])
    out: dict = {}
    for t in triangles:
        out.setdefault(find(t[0]), []).append(t)
    return list(out.values())


def _volume(triangles: list) -> float:
    ox, oy, oz = triangles[0][0]  # measured from a nearby point, so big coordinates cost no accuracy
    total = 0.0
    for t in triangles:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = ((x - ox, y - oy, z - oz) for x, y, z in t)
        total += ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)
    return abs(total) / 6


def _area(triangles: list) -> float:
    total = 0.0
    for a, b, c in triangles:
        u, v = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
        total += math.hypot(u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]) / 2
    return total


def _is_solid(piece: list) -> bool:
    """False for the paper-thin film left where one face just rests on another."""
    volume = _volume(piece)
    return volume > 1e-4 and volume / max(_area(piece) / 2, 1e-9) > 0.002


def _bounds(triangles: list) -> tuple[list, list]:
    return tuple([f(p[k] for t in triangles for p in t) for k in range(3)] for f in (min, max))


def _gaps(files: dict, apart: float) -> dict:
    """Room each way, in mm. None: more than REACH."""
    def first_hits(tries: dict) -> dict:
        moves = [(way, d) for way, ds in tries.items() for d in ds]
        found = _overlaps(files, [tuple(c * d for c in WAYS[w]) for w, d in moves], apart, EXTRA_TIME)
        hits = {move for move, pieces in zip(moves, found) if pieces}
        return {w: next((k for k, d in enumerate(ds) if (w, d) in hits), None) for w, ds in tries.items()}

    coarse = first_hits({w: STEPS for w in WAYS})
    out, finer = dict.fromkeys(WAYS), {}
    for way, k in coarse.items():
        if k == 0:
            out[way] = 0.0
        elif k is not None:
            low, high = STEPS[k - 1], STEPS[k]
            finer[way] = [round(low + (high - low) * n / 10, 4) for n in range(1, 11)]
    if finer:
        for way, k in first_hits(finer).items():
            steps = finer[way]
            step = steps[1] - steps[0]
            out[way] = round(steps[-1 if k is None else k] - step, 2)  # it still fitted one step earlier
    return out


def pair(a: list[colormesh.Part], b: list[colormesh.Part], gaps: bool = True) -> dict:
    """Compare two prints that are already in their places."""
    (alo, ahi), (blo, bhi) = colormesh.bounds(a), colormesh.bounds(b)
    between = {"xyz"[k]: round(max(blo[k] - ahi[k], alo[k] - bhi[k]), 2) for k in range(3)}
    if max(between.values()) > REACH:
        return {"result": "apart", "between_boxes_mm": {k: v for k, v in between.items() if v > 0}}
    files = {"a.stl": _stl(a), "b.stl": _stl(b)}
    apart = 2.1 * max(1.0, *(abs(v) for v in (*alo, *ahi)))  # an overlap lies inside the first print's box
    if shared := _overlaps(files, [(0, 0, 0)], 1)[0]:
        # A face resting on another can tie separate overlaps together. A tiny nudge off it parts them.
        nudges = [tuple(c * NUDGE for c in way) for way in WAYS.values()]
        try:
            tries = _overlaps(files, nudges, apart, EXTRA_TIME)
            best = max(range(len(tries)), key=lambda i: len(tries[i]))
            if len(tries[best]) > len(shared):
                shared = _overlaps(files, [nudges[best]], 1)[0]
        except openscad.BuildError as exc:
            if not exc.timed_out:
                raise
        shared.sort(key=_volume, reverse=True)
        places = []
        for lo, hi in map(_bounds, shared[:MAX_PLACES]):
            places.append({"size": [round(h - w, 2) for w, h in zip(lo, hi)], "min": [round(v, 2) + 0.0 for v in lo], "max": [round(v, 2) + 0.0 for v in hi]})
        out = {"result": "collide", "overlap_mm3": round(sum(map(_volume, shared)), 2), "overlaps": places}
        if len(shared) > MAX_PLACES:
            out["more_overlaps"] = len(shared) - MAX_PLACES
        return out
    if not gaps:
        return {"result": "clear"}
    try:
        room = _gaps(files, apart)
    except openscad.BuildError as exc:
        if not exc.timed_out:
            raise
        return {
            "result": "no collision",
            "gaps_not_measured": "It took OpenSCAD too long. The parts don't overlap, but the gap is unknown. "
            "Lower $fn, or ask the user to install a recent OpenSCAD, which is much faster at this.",
        }
    out = {
        "result": "touch" if 0.0 in room.values() else "clear",
        "second_can_move_mm": {w: f"more than {REACH:g}" if v is None else v for w, v in room.items()},
    }
    sides = {k: round((room[f"+{k}"] + room[f"-{k}"]) / 2, 2) for k in "xyz" if None not in (room[f"+{k}"], room[f"-{k}"])}
    if sides:
        out["gap_per_side_when_centered_mm"] = sides
    return out


def in_space(objects: list[dict], gaps: bool = True) -> tuple[list[dict], str]:
    """Every pair of prints in a space that is close enough to matter."""
    placed = [space.mesh_parts([one]) for one in objects]
    boxes = [colormesh.bounds(p) for p in placed]

    def distance(i: int, j: int) -> float:
        return max(max(boxes[j][0][k] - boxes[i][1][k], boxes[i][0][k] - boxes[j][1][k]) for k in range(3))

    near = sorted((d, i, j) for i, j in combinations(range(len(placed)), 2) if (d := distance(i, j)) <= (REACH if gaps else 0))
    names = labels(objects)
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda n: pair(placed[n[1]], placed[n[2]], gaps), near[:MAX_PAIRS]))
    rows = [{"first": names[i], "second": names[j], **r} for (_, i, j), r in zip(near, results)]
    note = f"{len(near) - MAX_PAIRS} more pairs are close together and were not checked." if len(near) > MAX_PAIRS else ""
    return rows, note


def labels(objects: list[dict]) -> list[str]:
    """Names for the report; copies are numbered."""
    names = [space._title(o["slug"]) for o in objects]
    return [f"{n} #{names[: i + 1].count(n)}" if names.count(n) > 1 else n for i, n in enumerate(names)]
