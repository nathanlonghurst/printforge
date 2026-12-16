"""Measure an STL without a mesh library: triangle count, bounding box, and
how many separate pieces it is made of."""

import re
import struct
from dataclasses import dataclass

VERTEX_RE = re.compile(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)")

# Counting pieces is a union-find over every triangle; past this size it
# costs more time than it is worth.
MAX_FACETS_FOR_PIECES = 400_000


@dataclass
class Mesh:
    facets: int
    min: tuple[float, float, float]
    max: tuple[float, float, float]
    pieces: int | None = None  # None when the mesh was too big to count

    @property
    def size(self) -> tuple[float, float, float]:
        return tuple(round(hi - lo, 3) for lo, hi in zip(self.min, self.max))


def _is_ascii(data: bytes) -> bool:
    # A binary STL may start with "solid" too, so also check the size the
    # header promises.
    if not data[:5].lower() == b"solid":
        return False
    if len(data) >= 84:
        count = struct.unpack("<I", data[80:84])[0]
        if 84 + count * 50 == len(data):
            return False
    return True


def _triangles(data: bytes):
    """Yield each triangle as 3 (x, y, z) tuples."""
    if _is_ascii(data):
        verts = [tuple(float(v) for v in m.groups()) for m in VERTEX_RE.finditer(data)]
        for i in range(0, len(verts) - 2, 3):
            yield verts[i], verts[i + 1], verts[i + 2]
    else:
        count = struct.unpack("<I", data[80:84])[0] if len(data) >= 84 else 0
        for f in range(count):
            base = 84 + f * 50 + 12
            yield tuple(struct.unpack_from("<3f", data, base + v * 12) for v in range(3))


def _count_pieces(triangles: list) -> int:
    """Connected components: triangles that share a vertex are one piece."""
    parent: dict = {}

    def find(v):
        root = v
        while parent[root] != root:
            root = parent[root]
        while parent[v] != root:
            parent[v], v = root, parent[v]
        return root

    for tri in triangles:
        for v in tri:
            parent.setdefault(v, v)
        a = find(tri[0])
        for v in tri[1:]:
            b = find(v)
            if a != b:
                parent[b] = a
    return len({find(v) for v in parent})


def measure(data: bytes) -> Mesh:
    triangles = list(_triangles(data))
    if not triangles:
        return Mesh(0, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), 0)
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    for tri in triangles:
        for xyz in tri:
            for i in range(3):
                if xyz[i] < lo[i]:
                    lo[i] = xyz[i]
                if xyz[i] > hi[i]:
                    hi[i] = xyz[i]
    pieces = _count_pieces(triangles) if len(triangles) <= MAX_FACETS_FOR_PIECES else None
    return Mesh(len(triangles), tuple(round(v, 3) for v in lo), tuple(round(v, 3) for v in hi), pieces)
