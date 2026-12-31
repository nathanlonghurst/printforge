"""Find undersides that would print in mid-air, with the model as it stands on
the bed. A slope is fine up to about 50 degrees from upright, and a short flat
bridge between two supports is fine too."""

from __future__ import annotations

import math

from .lettering import samples
from .stl import _triangles

STEEPEST = -math.sin(math.radians(50))  # a face pointing further down than this needs help
MAX_BRIDGE = 10.0  # mm
MAX_LIP = 2.0  # mm that may stick out unsupported
BED = 0.3  # mm above the lowest point that still counts as the first layers
MAX_FACETS = 200_000
MAX_LISTED = 3


def _down(tri: tuple) -> float:
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = tri
    ux, uy, uz, vx, vy, vz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    return nz / length if length else 0.0


def _regions(triangles: list) -> list[list[int]]:
    """Unsupported-looking triangles, grouped into connected undersides."""
    floor = min(p[2] for t in triangles for p in t)
    picked = [i for i, t in enumerate(triangles) if _down(t) < STEEPEST and max(p[2] for p in t) > floor + BED]
    corner: dict = {}
    for i in picked:
        for p in triangles[i]:
            corner.setdefault(p, []).append(i)
    seen, out = set(), []
    for i in picked:
        if i in seen:
            continue
        seen.add(i)
        group, stack = [], [i]
        while stack:
            j = stack.pop()
            group.append(j)
            for p in triangles[j]:
                for k in corner.pop(p, ()):
                    if k not in seen:
                        seen.add(k)
                        stack.append(k)
        out.append(group)
    return out


def _to_edge(x: float, y: float, edge: tuple) -> float:
    ax, ay, bx, by = edge
    dx, dy = bx - ax, by - ay
    size = dx * dx + dy * dy
    t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / size)) if size else 0.0
    return math.hypot(x - ax - t * dx, y - ay - t * dy)


def _bridge(x: float, y: float, edges: list) -> float:
    """Shortest straight bridge through this spot with support at both ends."""
    best = math.inf
    for angle in (0.013, 0.798, 1.583, 2.369):  # just off 0, 45, 90, 135 degrees, so no ray runs along an edge
        c, s = math.cos(angle), math.sin(angle)
        ends = [(math.inf, False), (math.inf, False)]
        for ax, ay, bx, by, held in edges:
            pa, pb = c * (ay - y) - s * (ax - x), c * (by - y) - s * (bx - x)
            if (pa > 0) == (pb > 0):
                continue
            ta, tb = c * (ax - x) + s * (ay - y), c * (bx - x) + s * (by - y)
            t = ta + (tb - ta) * pa / (pa - pb)
            side = t > 0
            if abs(t) < ends[side][0]:
                ends[side] = (abs(t), held)
        if ends[0][1] and ends[1][1]:
            best = min(best, ends[0][0] + ends[1][0])
    return best


def hints(stl: bytes) -> list[str]:
    triangles = list(_triangles(stl))
    if not triangles or len(triangles) > MAX_FACETS:
        return []
    regions = _regions(triangles)
    if not regions:
        return []
    owner = {i: n for n, group in enumerate(regions) for i in group}
    sides: dict = {}
    for i, t in enumerate(triangles):
        for k in range(3):
            sides.setdefault(frozenset((t[k], t[(k + 1) % 3])), []).append((i, t[(k + 2) % 3]))

    found = []
    for n, group in enumerate(regions):
        edges = []
        for i in group:
            t = triangles[i]
            for k in range(3):
                a, b = t[k], t[(k + 1) % 3]
                for j, tip in sides[frozenset((a, b))]:
                    if owner.get(j) != n:  # the model goes down from this edge: that holds it up
                        edges.append((a[0], a[1], b[0], b[1], tip[2] < (a[2] + b[2]) / 2 - 1e-4))
        held = [e[:4] for e in edges if e[4]]
        flat = [[p[:2] for p in triangles[i]] for i in group]
        bad, area, ledge, bridge = [], 0.0, 0.0, 0.0
        for x, y, size in samples(flat, max(20, min(150, 400_000 // max(len(edges), 1)))):
            reach = min((_to_edge(x, y, e) for e in held), default=math.inf)
            if reach <= MAX_LIP:
                continue
            span = _bridge(x, y, edges)
            if span <= MAX_BRIDGE:
                continue
            bad.append((x, y))
            area += size
            # The middle of a true bridge is as far from the ends as from anything else.
            if span < math.inf and reach > span / 4:
                bridge = max(bridge, span)
            else:
                ledge = max(ledge, reach)
        if area >= 4:
            found.append((area, bad, ledge, bridge, [p[2] for i in group for p in triangles[i]]))

    out = []
    for area, bad, ledge, bridge, zs in sorted(found, key=lambda f: -f[0])[:MAX_LISTED]:
        xs, ys = [p[0] for p in bad], [p[1] for p in bad]
        height = f"z = {min(zs):.1f}" if max(zs) - min(zs) < 0.2 else f"z = {min(zs):.1f} to {max(zs):.1f}"
        what = (
            "starts in mid-air, with nothing holding it up" if ledge == math.inf
            else f"is a bridge of about {bridge:.0f} mm, and bridges over {MAX_BRIDGE:.0f} mm sag" if bridge > 2 * ledge
            else f"sticks out about {ledge:.0f} mm with nothing under it"
        )
        out.append(
            f"Needs support: the underside at {height} mm, near x {sum(xs) / len(xs):.0f}, y {sum(ys) / len(ys):.0f} "
            f"(about {area:.0f} mm²), {what}. Turn the model, slope the underside to 45°, or tell the user to switch supports on."
        )
    if len(found) > MAX_LISTED:
        out.append(f"{len(found) - MAX_LISTED} smaller undersides need support too.")
    return out
