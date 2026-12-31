"""Cut a mesh with a flat plane and describe what the cut looks like.

This is how an AI finds a slot: a cut through a pocket shows a hole in the
outline, and a few probe lines through that hole find where it opens and how
deep it goes. Outlines with many points are summarized, never listed.
"""

import math
from collections import Counter
from itertools import combinations

MAX_OUTLINES = 12  # listed per slice, largest first
MAX_POCKETS = 4  # holes whose depth is probed
MAX_CORNERS = 12
MAX_EDGES = 8
MAX_POINTS = 5_000  # past this an outline only gets a bounding box
FLAT = 0.01  # mm an outline may bend and still count as straight


def _n(value: float) -> float:
    return round(value, 2) + 0.0  # + 0.0 turns -0.0 into 0.0


def _sides(loop: list) -> list[tuple]:
    return list(zip(loop, loop[1:] + loop[:1]))


def _loops(triangles: list, axis: int, at: float) -> tuple[list[list], int]:
    """Closed outlines of the cut as 2D points, and how many didn't close.

    A corner exactly on the plane counts as above it, so every triangle is
    crossed on 0 or 2 edges and a watertight mesh always gives closed loops."""
    u, v = (i for i in range(3) if i != axis)
    points: dict = {}
    links: dict = {}
    for tri in triangles:
        above = [p[axis] >= at for p in tri]
        if above[0] == above[1] == above[2]:
            continue
        ends = []
        for i, j in ((0, 1), (1, 2), (2, 0)):
            if above[i] == above[j]:
                continue
            a, b = (tri[i], tri[j]) if above[i] else (tri[j], tri[i])
            key = tuple(round(c, 5) for c in (*a, *b))
            if key not in points:
                t = (a[axis] - at) / (a[axis] - b[axis])
                points[key] = (a[u] + t * (b[u] - a[u]), a[v] + t * (b[v] - a[v]))
            ends.append(key)
        links.setdefault(ends[0], []).append(ends[1])
        links.setdefault(ends[1], []).append(ends[0])

    closed, broken = [], 0
    for first in links:
        while links[first]:
            path, here = [first], first
            while links[here]:
                there = links[here].pop()
                links[there].remove(here)
                here = there
                if here == first:
                    break
                path.append(here)
            if here != first:
                broken += 1
            elif len(path) > 2:
                closed.append([points[k] for k in path])
    return closed, broken


def _area(loop: list) -> float:
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in _sides(loop))) / 2


def _box(loop: list) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in loop], [p[1] for p in loop]
    return min(xs), max(xs), min(ys), max(ys)


def _inside(p: tuple, loop: list) -> bool:
    x, y = p
    hit = False
    for (ax, ay), (bx, by) in _sides(loop):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            hit = not hit
    return hit


def _simplify(loop: list) -> list:
    """Douglas-Peucker on a closed loop: drop points that don't bend it."""
    start = loop.index(min(loop))
    loop = loop[start:] + loop[:start]
    far = max(range(len(loop)), key=lambda i: math.dist(loop[0], loop[i]))
    loop = [*loop, loop[0]]
    keep, stack = {0, far}, [(0, far), (far, len(loop) - 1)]
    while stack:
        i, j = stack.pop()
        (ax, ay), (bx, by) = loop[i], loop[j]
        length = math.hypot(bx - ax, by - ay)
        best, where = FLAT, None
        for k in range(i + 1, j):
            px, py = loop[k]
            off = abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / length if length > 1e-9 else math.hypot(px - ax, py - ay)
            if off > best:
                best, where = off, k
        if where is not None:
            keep.add(where)
            stack += [(i, where), (where, j)]
    return [loop[k] for k in sorted(keep)]


def _surface(points: list[tuple], center: tuple) -> tuple[float, float, bool]:
    """The flat surface most probes (x, y, height) agree on.

    Returns its height at the center, its tilt in degrees, and whether every
    probe agreed. Real parts are often turned by a fraction of a degree, so
    comparing two heights only makes sense at the same spot."""
    solid = [p for p in points if math.isfinite(p[2])]
    if len(solid) * 2 <= len(points):
        return points[0][2] if not solid else next(p[2] for p in points if not math.isfinite(p[2])), 0.0, not solid

    def agree(plane: tuple) -> int:
        a, b, c = plane
        return sum(abs(a * (x - center[0]) + b * (y - center[1]) + c - w) < 0.02 for x, y, w in solid)

    best = (0.0, 0.0, Counter(round(p[2], 3) for p in solid).most_common(1)[0][0])
    score = agree(best)
    some = solid[:: max(1, len(solid) // 14)]
    for p, q, r in combinations(some, 3):
        ux, uy, uw = (q[i] - p[i] for i in range(3))
        vx, vy, vw = (r[i] - p[i] for i in range(3))
        det = ux * vy - uy * vx
        if abs(det) < 1e-3:
            continue
        a, b = (uw * vy - vw * uy) / det, (ux * vw - vx * uw) / det
        plane = (a, b, p[2] - a * (p[0] - center[0]) - b * (p[1] - center[1]))
        if abs(a) < 1 and abs(b) < 1 and (n := agree(plane)) > score:
            best, score = plane, n
    if score * 3 < len(solid):  # curved: no single flat surface
        return sorted(p[2] for p in solid)[len(solid) // 2], 0.0, False
    return best[2], math.degrees(math.atan(math.hypot(best[0], best[1]))), score == len(points)


def _pocket(triangles: list, axis: int, at: float, loop: list, simple: list) -> dict | None:
    """Follow the cut's axis through a hole: where it opens, where it stops."""
    u, v = (i for i in range(3) if i != axis)
    x0, x1, y0, y1 = _box(loop)
    near = [
        t for t in triangles
        if min(t[0][u], t[1][u], t[2][u]) <= x1 + 1 and max(t[0][u], t[1][u], t[2][u]) >= x0 - 1
        and min(t[0][v], t[1][v], t[2][v]) <= y1 + 1 and max(t[0][v], t[1][v], t[2][v]) >= y0 - 1
    ]

    def reach(p: tuple) -> tuple[float, float, bool]:
        """Nearest surface below and above the cut at p, and if p is solid."""
        below, above, crossings = -math.inf, math.inf, 0
        px, py = p
        for a, b, c in near:
            ab = (b[u] - a[u]) * (py - a[v]) - (b[v] - a[v]) * (px - a[u])
            bc = (c[u] - b[u]) * (py - b[v]) - (c[v] - b[v]) * (px - b[u])
            ca = (a[u] - c[u]) * (py - c[v]) - (a[v] - c[v]) * (px - c[u])
            if not ((ab > 0) == (bc > 0) == (ca > 0)) or not (total := ab + bc + ca):
                continue
            w = (bc * a[axis] + ca * b[axis] + ab * c[axis]) / total
            if w >= at:
                above, crossings = min(above, w), crossings + 1
            else:
                below = max(below, w)
        return below, above, crossings % 2 == 1

    # Uneven steps keep probes off the symmetry lines where triangle edges run.
    steps = (0.043, 0.171, 0.337, 0.519, 0.683, 0.841, 0.963)
    grid = [(x0 + s * (x1 - x0), y0 + (t + 0.0031) * (y1 - y0)) for s in steps for t in steps]
    gaps = [(*p, *hit) for p in grid if _inside(p, loop) and not (hit := reach(p))[2]]
    # Just outside the hole's edge, the same line runs through the wall around it.
    walls = []
    for a, b in sorted(_sides(simple), key=lambda e: -math.dist(*e))[:12]:
        length = math.dist(a, b) or 1.0
        dx, dy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        for off in (0.4, -0.4, 0.9, -0.9):
            p = (a[0] + 0.47 * length * dx - off * dy, a[1] + 0.47 * length * dy + off * dx)
            if not _inside(p, loop) and (hit := reach(p))[2]:
                walls.append((*p, *hit))
    if not gaps or not walls:
        return None

    name = "xyz"[axis]
    center = ((x0 + x1) / 2, (y0 + y1) / 2)
    faces = [_surface([(x, y, hit[i]) for x, y, *hit in walls], center) for i in (0, 1)]
    floors = [_surface([(x, y, hit[i]) for x, y, *hit in gaps], center) for i in (0, 1)]
    face, floor = [f[0] for f in faces], [f[0] for f in floors]
    opens = (floor[0] < face[0] - 0.02, floor[1] > face[1] + 0.02)
    if opens[0] == opens[1]:
        low, high = face if opens[0] else floor
        kind = "goes through" if opens[0] else "closed inside"
        return {"type": kind, "from": {name: _n(low)}, "to": {name: _n(high)}, "depth": _n(high - low)}
    way = 0 if opens[0] else 1
    bottom = floor[1 - way]
    out = {
        "type": "pocket",
        "opens_at": {name: _n(face[way])},
        "floor_at": {name: _n(bottom)},
        "depth": _n(abs(bottom - face[way])),
    }
    if floors[1 - way][1] > 0.05:
        out["floor_tilt_degrees"] = _n(floors[1 - way][1])
    if not floors[1 - way][2]:
        out["floor_varies"] = "part of the floor is a hole, step or curve"
    return out


def _describe(loop: list, names: str, kind: str) -> tuple[dict, list]:
    x0, x1, y0, y1 = _box(loop)
    w, h = x1 - x0, y1 - y0

    def pair(a: float, b: float) -> dict:
        return {names[0]: _n(a), names[1]: _n(b)}

    out: dict = {"kind": kind, "size": pair(w, h), "min": pair(x0, y0), "max": pair(x1, y1)}
    if len(loop) > MAX_POINTS:
        out["shape"] = "very detailed"
        return out, loop
    simple = _simplify(loop)
    radii = [math.dist(((x0 + x1) / 2, (y0 + y1) / 2), p) for p in loop]
    if _area(loop) > 0.995 * w * h:
        out["shape"] = "rectangle"
    elif len(simple) >= 8 and min(radii) > 0.98 * max(radii):
        out["shape"] = "circle"
        out["diameter"] = _n(2 * max(radii))
    elif len(simple) <= MAX_CORNERS:
        out["shape"] = f"{len(simple)} corners"
        out["corners"] = [[_n(a), _n(b)] for a, b in simple]
    else:
        out["shape"] = "curved or detailed"
        # Long straight runs show flats, and notches that cut into the edge.
        runs = [e for e in _sides(simple) if math.dist(*e) >= max(1.0, 0.04 * max(w, h))]
        if runs:
            runs.sort(key=lambda e: -math.dist(*e))
            out["straight_edges"] = [[[_n(c) for c in p] for p in e] for e in runs[:MAX_EDGES]]
    return out, simple


def cut(meshes: list[tuple[str, list]], box: tuple[tuple, tuple], axis: str, at: float) -> dict:
    """Slice parts [(id, triangles)] at one position on "x", "y" or "z"."""
    k = "xyz".index(axis)
    names = "xyz".replace(axis, "")
    out: dict = {"axis": axis, "at": at}
    lo, hi = box[0][k], box[1][k]
    if not lo - 0.005 <= at <= hi + 0.005:
        out["note"] = f"Nothing here: this part runs from {axis} = {_n(lo)} to {_n(hi)}."
        return out
    # Exactly on an outer face there is nothing to cut, so look just inside it.
    plane = min(max(at, lo + 0.001), hi - 0.001) if hi - lo > 0.002 else at

    found, total, broken = [], 0, 0
    for part_id, triangles in meshes:
        loops, bad = _loops(triangles, k, plane)
        broken += bad
        sized = sorted(((_area(loop), loop) for loop in loops), key=lambda s: -s[0])
        sized = [s for s in sized if s[0] > 0.01]
        total += len(sized)
        # Only a larger outline can contain a smaller one.
        around: list = []
        for area, loop in sized[:MAX_OUTLINES]:
            b = _box(loop)
            depth = sum(
                o[0] <= b[0] and o[1] >= b[1] and o[2] <= b[2] and o[3] >= b[3] and _inside(loop[0], outer)
                for o, outer in around
            )
            around.append((b, loop))
            found.append((area, "hole" if depth % 2 else "outer edge", part_id, loop, triangles))
    found.sort(key=lambda f: -f[0])

    pockets, outlines = 0, []
    for _, kind, part_id, loop, triangles in found[:MAX_OUTLINES]:
        row, simple = _describe(loop, names, kind)
        if part_id:
            row = {"part": part_id, **row}
        if kind == "hole" and pockets < MAX_POCKETS and len(loop) <= MAX_POINTS:
            pockets += 1
            if pocket := _pocket(triangles, k, plane, loop, simple):
                row["pocket"] = pocket
        outlines.append(row)
    if total > len(outlines):
        out["smaller_outlines_not_listed"] = total - len(outlines)
    if broken:
        out["note"] = f"{broken} outline(s) didn't close, so the mesh has gaps here. Sizes may be off."
    out["outlines"] = outlines
    return out
