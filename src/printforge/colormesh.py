"""Colored meshes: read the 3MF OpenSCAD writes, hand it to the browser, and
write a print-ready 3MF with one named part per color.

OpenSCAD 2022+ keeps color() in its 3MF as one color per triangle. Older
builds write no color, and the whole model comes back as one uncolored part.
"""

from __future__ import annotations

import io
import json
import re
import struct
import zipfile
from array import array
from dataclasses import dataclass, field, replace
from xml.etree import ElementTree as ET
from xml.sax.saxutils import quoteattr

CORE = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
# What OpenSCAD calls a face that no color() touched.
UNCOLORED = "Default"
# OpenSCAD paints the walls of a cut this green when the cutting shape has no
# color of its own. It is a screen color, not something the author chose.
CUT_FACE = "#9DCB51"

Point = tuple[float, float, float]


@dataclass
class Part:
    """Triangles that share one color. color is "#RRGGBB", or None if unset."""

    name: str
    color: str | None
    triangles: list[tuple[Point, Point, Point]] = field(default_factory=list)
    item: str = ""  # which object on the build plate it belongs to, for imported files


def normal_hex(color: str | None) -> str | None:
    """"#abcdefff" -> "#ABCDEF"; anything that isn't a color -> None."""
    text = (color or "").strip()[:7]
    return text.upper() if HEX_RE.match(text) else None


def _objects(data: bytes) -> list[dict[str | None, list]]:
    """Per object in an OpenSCAD 3MF: {color: triangles}."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        root = ET.fromstring(archive.read("3D/3dmodel.model"))
    palettes = {
        group.get("id"): [
            None if base.get("name") == UNCOLORED else normal_hex(base.get("displaycolor"))
            for base in group.iter(f"{CORE}base")
        ]
        for group in root.iter(f"{CORE}basematerials")
    }

    def color_of(pid, index):
        palette = palettes.get(pid, [])
        i = int(index or 0)
        return palette[i] if i < len(palette) else None

    out = []
    for obj in root.iter(f"{CORE}object"):
        points = [(float(v.get("x")), float(v.get("y")), float(v.get("z"))) for v in obj.iter(f"{CORE}vertex")]
        by_color: dict[str | None, list] = {}
        for tri in obj.iter(f"{CORE}triangle"):
            color = color_of(tri.get("pid") or obj.get("pid"), tri.get("p1") or obj.get("pindex"))
            by_color.setdefault(color, []).append(tuple(points[int(tri.get(k))] for k in ("v1", "v2", "v3")))
        if CUT_FACE in by_color:
            real = [c for c in by_color if c not in (CUT_FACE, None)]
            owner = real[0] if len(real) == 1 and None not in by_color else None
            by_color.setdefault(owner, []).extend(by_color.pop(CUT_FACE))
        if by_color:
            out.append(by_color)
    return out


def _merge(objects: list[dict[str | None, list]]) -> list[Part]:
    merged: dict[str | None, list] = {}
    for by_color in objects:
        for color, triangles in by_color.items():
            merged.setdefault(color, []).extend(triangles)
    return [Part(color or "Model", color, tris) for color, tris in merged.items()]


def read(data: bytes) -> list[Part]:
    """One Part per color, from a 3MF that OpenSCAD wrote."""
    return _merge(_objects(data))


def recolor(parts: list[Part], colors: dict[str, str] | None) -> list[Part]:
    """Swap colors: {"#8E1B22": "#0044CC"}. The key "" means faces with no color."""
    swap = {(k.upper() if k else ""): normal_hex(v) for k, v in (colors or {}).items()}
    return [replace(p, color=swap.get(p.color or "") or p.color) for p in parts]


def bounds(parts: list[Part]) -> tuple[list[float], list[float]]:
    lo, hi = [float("inf")] * 3, [float("-inf")] * 3
    for part in parts:
        for tri in part.triangles:
            for point in tri:
                for i in range(3):
                    lo[i] = min(lo[i], point[i])
                    hi[i] = max(hi[i], point[i])
    return lo, hi


def pack(parts: list[Part]) -> bytes:
    """The viewer's mesh format: a 4-byte header length, a JSON header, then
    every part's triangles as little-endian float32, back to back."""
    header, body = [], array("f")
    for part in parts:
        header.append({"name": part.name, "color": part.color, "triangles": len(part.triangles), "item": part.item})
        for tri in part.triangles:
            for point in tri:
                body.extend(point)
    if struct.pack("=H", 1) != struct.pack("<H", 1):
        body.byteswap()
    text = json.dumps({"parts": header}).encode("utf8")
    text += b" " * (-len(text) % 4)  # keeps the floats 4-byte aligned
    return struct.pack("<I", len(text)) + text + body.tobytes()


def to_stl(parts: list[Part]) -> bytes:
    """Binary STL. Normals are left at zero; slicers work them out."""
    count = sum(len(p.triangles) for p in parts)
    out = bytearray(b"PrintForge".ljust(80, b" ") + struct.pack("<I", count))
    for part in parts:
        for a, b, c in part.triangles:
            out += struct.pack("<12fH", 0, 0, 0, *a, *b, *c, 0)
    return bytes(out)


def _is_split(objects: list[dict[str | None, list]]) -> bool:
    """True when every object has one color, so each color is a closed solid."""
    return all(len(by_color) == 1 for by_color in objects)


def _mesh_xml(triangles: list) -> str:
    index: dict[Point, int] = {}
    faces = []
    for tri in triangles:
        a, b, c = (index.setdefault(p, len(index)) for p in tri)
        if a != b and b != c and a != c:
            faces.append(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>')
    points = "".join(f'<vertex x="{x!r}" y="{y!r}" z="{z!r}"/>' for x, y, z in index)
    return f"<mesh><vertices>{points}</vertices><triangles>{''.join(faces)}</triangles></mesh>"


def write(parts: list[Part], title: str) -> bytes:
    """A standard 3MF: one object made of one named part per color."""
    resources = ['<basematerials id="1">']
    resources += [f'<base name={quoteattr(p.name)} displaycolor="{p.color or "#B8B8B8"}FF"/>' for p in parts]
    resources.append("</basematerials>")
    for i, part in enumerate(parts):
        resources.append(f'<object id="{i + 2}" type="model" name={quoteattr(part.name)} pid="1" pindex="{i}">{_mesh_xml(part.triangles)}</object>')
    top = len(parts) + 2
    if len(parts) == 1:
        top = 2
    else:
        components = "".join(f'<component objectid="{i + 2}"/>' for i in range(len(parts)))
        resources.append(f'<object id="{top}" type="model" name={quoteattr(title)}><components>{components}</components></object>')
    safe_title = title.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    model = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
        f'<metadata name="Title">{safe_title}</metadata><metadata name="Application">PrintForge</metadata>'
        f'<resources>{"".join(resources)}</resources><build><item objectid="{top}"/></build></model>'
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>',
        )
        archive.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>',
        )
        archive.writestr("3D/3dmodel.model", model)
    return out.getvalue()


def _close(a: list[Part], b: list[Part]) -> bool:
    return all(abs(x - y) < 0.01 for p, q in zip(bounds(a), bounds(b)) for x, y in zip(p, q))


def print_3mf(source: str, title: str, colors: dict[str, str] | None = None) -> bytes:
    """Build the 3MF people print. Several colors become separate named parts,
    each a closed solid, so a slicer can give each its own filament."""
    from . import openscad

    plain = openscad.build(source, "3mf").data
    parts = read(plain)
    if not parts:
        return plain
    if len(parts) > 1:
        # Keep the top-level shapes apart instead of merging them, so cutting
        # the model by color doesn't leave open shells.
        try:
            split = _objects(openscad.build(source, "3mf", keep_parts=True).data)
        except openscad.BuildError:
            split = []
        solid = _merge(split)
        if split and _is_split(split) and _close(solid, parts):
            parts = solid
        elif not colors:
            return plain  # one shape with painted faces: OpenSCAD's own file says that best
    parts = recolor(parts, colors)
    for i, part in enumerate(parts, 1):
        part.name = title if len(parts) == 1 else f"Color {i} {part.color or ''}".strip()
    return write(parts, title)
