"""Measure a 3MF, STL or SCAD file someone already has.

Files may come from strangers, so nothing is unpacked to disk or executed: a
3MF is read in memory with hard caps, XML with a DOCTYPE is refused, and any
bad file becomes an ImportFileError with a message the AI can pass on.

Two sets of coordinates matter, and mixing them up is the classic mistake:
"own" is the object as it was designed; "on plate" adds the build item's
transform, which often lays the part on its back. Everything is in mm.
"""

import array
import hashlib
import io
import json
import math
import re
import struct
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from xml.parsers import expat

from . import colormesh, diagnose, openscad, params, rules, slicing, stl, workspace

FORMATS = ("3mf", "stl", "scad")
MB = 1024 * 1024
MAX_FILE_BYTES = 200 * MB
MAX_SCAD_BYTES = 30 * MB
MAX_ZIP_ENTRIES = 5_000
MAX_XML_BYTES = 300 * MB  # all model XML together, after decompression
MAX_CONFIG_BYTES = 20 * MB
MAX_TRIANGLES = 3_000_000  # after repeating components
MAX_NODES = 5_000  # objects, components and build items
MAX_COLORS = 100_000
MAX_DEPTH = 32
MAX_PICTURE_TRIANGLES = 1_500_000
MAX_SLICES = 6

# Designed files run to several MB of point lists, which can take far longer
# than anything an AI writes in a chat.
SCAD_TIMEOUT = 180

MAX_ITEMS_LISTED = 40
MAX_PARTS_LISTED = 120
MAX_PARAMETERS_LISTED = 60

UNITS = {"micron": 0.001, "millimeter": 1.0, "centimeter": 10.0, "inch": 25.4, "foot": 304.8, "meter": 1000.0}
IDENTITY = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0)
NO_COLOR = (None, 0)
TOO_MANY_TRIANGLES = f"The file has more than {MAX_TRIANGLES:,} triangles, which is too many to measure."


class ImportFileError(ValueError):
    """The file can't be read. The message is meant for the AI and the user."""


# --- shapes ---------------------------------------------------------------


@dataclass
class Mesh:
    verts: array.array  # x, y, z, x, y, z ... in mm
    tris: array.array  # vertex numbers, three per triangle
    lo: tuple = (0.0, 0.0, 0.0)
    hi: tuple = (0.0, 0.0, 0.0)

    def __post_init__(self) -> None:
        if not all(map(math.isfinite, self.verts)):
            raise ImportFileError("The file has a point that is not a real number, so it can't be measured.")
        if self.tris and max(self.tris) >= len(self.verts) // 3:
            raise ImportFileError("The file is damaged: a triangle uses a point that doesn't exist.")
        if self.verts:
            self.lo = tuple(min(self.verts[i::3]) for i in range(3))
            self.hi = tuple(max(self.verts[i::3]) for i in range(3))

    @property
    def triangles(self) -> int:
        return len(self.tris) // 3


@dataclass
class Part:
    id: str
    name: str
    mesh: Mesh
    matrix: tuple  # mesh -> the item's own coordinates
    colors: list[str] = field(default_factory=list)  # most used first
    role: str = ""  # set when it isn't solid plastic, e.g. "negative_part"
    face_colors: list | None = None  # one color per triangle, only when they differ


@dataclass
class Item:
    id: str
    name: str
    matrix: tuple  # own coordinates -> build plate
    parts: list[Part]
    printable: bool = True

    @property
    def solid(self) -> list[Part]:
        return [p for p in self.parts if not p.role] or self.parts


@dataclass
class Model:
    format: str
    units: str
    items: list[Item]
    notes: list[str] = field(default_factory=list)
    parameters: list[dict] | None = None
    build_seconds: float | None = None


def _compose(first: tuple, then: tuple) -> tuple:
    """3MF multiplies row vectors: point * first * then."""
    out = [sum(first[r * 3 + k] * then[3 * k + i] for k in range(3)) for r in range(4) for i in range(3)]
    return tuple(out[:9]) + tuple(v + t for v, t in zip(out[9:], then[9:]))


def _apply(m: tuple, x: float, y: float, z: float) -> tuple:
    return (
        x * m[0] + y * m[3] + z * m[6] + m[9],
        x * m[1] + y * m[4] + z * m[7] + m[10],
        x * m[2] + y * m[5] + z * m[8] + m[11],
    )


def _bounds(mesh: Mesh, m: tuple) -> tuple[tuple, tuple]:
    axis_aligned = all(sum(abs(m[r * 3 + c]) > 1e-9 for r in range(3)) <= 1 for c in range(3))
    if axis_aligned:  # the box's own corners are enough
        ends = list(zip(mesh.lo, mesh.hi))
        points = [_apply(m, x, y, z) for x in ends[0] for y in ends[1] for z in ends[2]]
    else:
        it = iter(mesh.verts)
        points = [_apply(m, x, y, z) for x, y, z in zip(it, it, it)]
    axes = list(zip(*points))
    return tuple(map(min, axes)), tuple(map(max, axes))


def _merge(boxes: list) -> tuple[tuple, tuple]:
    return (
        tuple(min(b[0][i] for b in boxes) for i in range(3)),
        tuple(max(b[1][i] for b in boxes) for i in range(3)),
    )


def _item_box(item: Item, plate: bool = False) -> tuple[tuple, tuple]:
    return _merge([_bounds(p.mesh, _compose(p.matrix, item.matrix) if plate else p.matrix) for p in item.solid])


def _triangles(mesh: Mesh, matrix: tuple) -> list[tuple]:
    it = iter(mesh.verts)
    points = [_apply(matrix, x, y, z) for x, y, z in zip(it, it, it)]
    a, b, c, d, e, f, g, h, i = matrix[:9]
    mirrored = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g) < 0
    ids = iter(mesh.tris)
    if mirrored:  # keep the outside facing out
        return [(points[p], points[r], points[q]) for p, q, r in zip(ids, ids, ids)]
    return [(points[p], points[q], points[r]) for p, q, r in zip(ids, ids, ids)]


# --- 3MF ------------------------------------------------------------------


@dataclass
class _Object:
    name: str = ""
    type: str = "model"
    material: tuple = NO_COLOR  # (palette id, index)
    mesh: Mesh | None = None
    materials: dict = field(default_factory=dict)  # material -> number
    face_materials: array.array = field(default_factory=lambda: array.array("I"))
    components: list = field(default_factory=list)  # (file, object id, matrix)


@dataclass
class _ModelFile:
    objects: dict = field(default_factory=dict)
    items: list = field(default_factory=list)  # (file, object id, matrix, printable)
    palettes: dict = field(default_factory=dict)  # id -> [color, ...]
    unit: str = "millimeter"
    notes: set = field(default_factory=set)


def _clean(text: str | None, limit: int = 80) -> str:
    """Names come from the file: one short line, no control characters."""
    text = " ".join("".join(c if c.isprintable() else " " for c in (text or "")[:4000]).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _matrix(text: str | None, scale: float) -> tuple:
    if not text:
        return IDENTITY
    values = tuple(float(v) for v in text.split())
    if len(values) != 12 or not all(map(math.isfinite, values)):
        raise ImportFileError("The 3MF is damaged: a part's position is not 12 numbers.")
    return values[:9] + tuple(v * scale for v in values[9:])


def _key(path: str) -> str:
    return path.lstrip("/").lower()


class _Package:
    """The zip, read in memory and within limits."""

    def __init__(self, data: bytes):
        too_many = f"The 3MF holds too many files inside; the limit is {MAX_ZIP_ENTRIES:,}."
        # Counted before opening, because zipfile builds an object per entry.
        if data.count(b"PK\x01\x02") > MAX_ZIP_ENTRIES:
            raise ImportFileError(too_many)
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(data))
        except (zipfile.BadZipFile, ValueError, OSError, NotImplementedError, struct.error) as exc:
            raise ImportFileError("This is not a working 3MF file (a 3MF is a zip, and this one can't be opened).") from exc
        self.entries = {_key(i.filename): i for i in self.zip.infolist()}
        self.xml_left = MAX_XML_BYTES

    def has(self, name: str) -> bool:
        return _key(name) in self.entries

    def chunks(self, name: str, limit: int):
        info = self.entries.get(_key(name))
        if info is None:
            raise ImportFileError(f"The 3MF is incomplete: {_clean(name)} is missing.")
        if info.flag_bits & 0x1 or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise ImportFileError("The 3MF is encrypted or uses an unusual compression, so it can't be read.")
        seen = 0
        try:
            with self.zip.open(info) as stream:
                while chunk := stream.read(MB):
                    seen += len(chunk)  # count real bytes; the header can lie
                    if seen > limit:
                        raise ImportFileError("The 3MF unpacks to far more data than a print file needs, so it was not read.")
                    yield chunk
        except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError, NotImplementedError) as exc:
            raise ImportFileError(f"The 3MF is damaged: {_clean(name)} can't be unpacked.") from exc

    def xml(self, name: str, start, end=None, limit: int | None = None) -> None:
        """Stream an XML entry through start(local_name, attributes)."""

        def refuse(*_):
            raise ImportFileError("The 3MF contains a DOCTYPE, which real 3MF files never have. It was not read.")

        parser = expat.ParserCreate(namespace_separator=" ")
        parser.StartDoctypeDeclHandler = refuse  # no DTD means no entity tricks
        parser.StartElementHandler = lambda tag, attrs: start(tag.rpartition(" ")[2], attrs)
        if end:
            parser.EndElementHandler = lambda tag: end(tag.rpartition(" ")[2])
        try:
            for chunk in self.chunks(name, self.xml_left if limit is None else limit):
                if limit is None:
                    self.xml_left -= len(chunk)
                parser.Parse(chunk, False)
            parser.Parse(b"", True)
        except ImportFileError:
            raise
        except (expat.ExpatError, ValueError, KeyError, OverflowError, TypeError, LookupError) as exc:
            raise ImportFileError(f"The 3MF is damaged: {_clean(name)} is not valid ({_clean(str(exc), 100)}).") from exc


def _read_model_file(package: _Package, path: str, budget: dict) -> _ModelFile:
    out = _ModelFile()
    scale = 1.0
    obj: _Object | None = None
    verts = tris = None
    palette: list | None = None

    def spend(what: str, message: str) -> None:
        budget[what] -= 1
        if budget[what] < 0:
            raise ImportFileError(message)

    def target(at: dict) -> tuple:
        """The production extension lets a reference point into another file."""
        other = next((v for k, v in at.items() if k.endswith(" path")), None)
        return other or path, at["objectid"], _matrix(at.get("transform"), scale)

    def start(tag: str, at: dict) -> None:
        nonlocal scale, obj, verts, tris, palette
        if tag == "vertex" and verts is not None:
            verts.extend((float(at["x"]) * scale, float(at["y"]) * scale, float(at["z"]) * scale))
        elif tag == "triangle" and tris is not None:
            tris.extend((int(at["v1"]), int(at["v2"]), int(at["v3"])))
            material = obj.material
            if "p1" in at:
                material = (at.get("pid", material[0]), int(at["p1"]))
            obj.face_materials.append(obj.materials.setdefault(material, len(obj.materials)))
            if "paint_color" in at or "mmu_segmentation" in at:
                out.notes.add("Some faces are painted by hand in the slicer; those colors are not listed.")
            spend("triangles", TOO_MANY_TRIANGLES)
        elif tag == "model":
            out.unit = at.get("unit", "millimeter").strip().lower()
            if out.unit not in UNITS:
                raise ImportFileError(f"The 3MF uses an unknown unit, {_clean(out.unit, 30)!r}.")
            scale = UNITS[out.unit]
        elif tag == "object":
            spend("nodes", f"The 3MF has more than {MAX_NODES:,} parts, which is too many to read.")
            material = (at["pid"], int(at.get("pindex", 0))) if "pid" in at else NO_COLOR
            obj = out.objects[at["id"]] = _Object(at.get("name", ""), at.get("type", "model"), material)
        elif tag == "mesh" and obj is not None:
            verts, tris = array.array("d"), array.array("I")
        elif tag == "component" and obj is not None:
            spend("nodes", f"The 3MF has more than {MAX_NODES:,} parts, which is too many to read.")
            obj.components.append(target(at))
        elif tag == "item":
            spend("nodes", f"The 3MF has more than {MAX_NODES:,} parts, which is too many to read.")
            out.items.append((*target(at), at.get("printable", "1") not in ("0", "false")))
        elif tag in ("basematerials", "colorgroup"):
            palette = out.palettes[at["id"]] = []
        elif tag in ("base", "color") and palette is not None:
            spend("colors", f"The 3MF lists more than {MAX_COLORS:,} colors, which is too many to read.")
            # "Default" is what OpenSCAD calls a face no color() touched.
            unset = tag == "base" and at.get("name") == colormesh.UNCOLORED
            palette.append(None if unset else colormesh.normal_hex(at.get("displaycolor" if tag == "base" else "color")))
        elif tag == "beamlattice":
            out.notes.add("The file contains a beam lattice, which is not measured.")

    def end(tag: str) -> None:
        nonlocal obj, verts, tris, palette
        if tag == "mesh" and verts is not None:
            obj.mesh = Mesh(verts, tris)
            verts = tris = None
        elif tag == "object":
            obj = None
        elif tag in ("basematerials", "colorgroup"):
            palette = None

    package.xml(path, start, end)
    return out


def _root_model(package: _Package) -> str:
    found: list[str] = []

    def start(tag, at):
        if tag == "Relationship" and at.get("Type", "").endswith("/3dmodel"):
            found.append(at.get("Target", ""))

    if package.has("_rels/.rels"):
        package.xml("_rels/.rels", start, limit=MB)
    for name in [*found, "3D/3dmodel.model"]:
        if package.has(name):
            return name
    raise ImportFileError("This zip has no 3D model inside, so it isn't a 3MF print file.")


def _bambu_settings(package: _Package) -> tuple[dict, list]:
    """Names and filaments from Bambu Studio / OrcaSlicer, when present:
    ({object id: {"name", "extruder", "parts": {part id: {...}}}}, colors)."""
    objects: dict = {}
    current: list = []  # the open object, then the open part

    def start(tag, at):
        if tag == "object":
            current[:] = [objects.setdefault(at.get("id", ""), {"parts": {}})]
        elif tag == "part" and current:
            current[1:] = [{"subtype": at.get("subtype", "normal_part")}]
            current[0]["parts"][at.get("id", "")] = current[1]
        elif tag == "metadata" and current and at.get("key") in ("name", "extruder"):
            current[-1][at["key"]] = at.get("value", "")

    def end(tag):
        if tag == "part":
            del current[1:]
        elif tag == "object":
            current.clear()

    # These files only add names and colors, so a broken one never blocks measuring.
    filaments = None
    try:
        if package.has("Metadata/model_settings.config"):
            package.xml("Metadata/model_settings.config", start, end, limit=MAX_CONFIG_BYTES)
        if package.has("Metadata/project_settings.config"):
            raw = b"".join(package.chunks("Metadata/project_settings.config", MAX_CONFIG_BYTES))
            filaments = json.loads(raw).get("filament_colour")
    except (ValueError, AttributeError, RecursionError):
        pass
    return objects, filaments if isinstance(filaments, list) else []


def _filament(part: dict, obj: dict, filaments: list) -> str | None:
    """Bambu numbers extruders from 1; 0 or nothing means "same as the object"."""
    for number in (part.get("extruder"), obj.get("extruder"), "1"):
        if number and re.fullmatch(r"[0-9]{1,4}", number) and int(number) > 0:
            index = int(number) - 1
            return colormesh.normal_hex(str(filaments[index])) if index < len(filaments) else None
    return None


def _colors(obj: _Object, palettes: dict, fallback: str | None) -> tuple[list[str], list | None]:
    """(colors used, most common first; one color per triangle if they differ)"""
    table = []
    for group, index in obj.materials:
        palette = palettes.get(group, [])
        table.append((palette[index] if 0 <= index < len(palette) else None) or fallback)
    if len(set(table)) <= 1:
        return [c for c in table[:1] if c], None
    faces = [table[n] for n in obj.face_materials]
    count = {c: faces.count(c) for c in set(table)} if len(set(table)) <= 32 else dict.fromkeys(table, 0)
    return [c for c in sorted(count, key=count.get, reverse=True) if c], faces


def _unique(wanted: str, used: dict) -> str:
    used[wanted] = used.get(wanted, 0) + 1
    return wanted if used[wanted] == 1 else f"{wanted}#{used[wanted]}"


def read_3mf(data: bytes) -> Model:
    package = _Package(data)
    root_path = _root_model(package)
    files: dict[str, _ModelFile] = {}
    budget = {"triangles": MAX_TRIANGLES, "nodes": MAX_NODES * 4, "colors": MAX_COLORS}

    def load(path: str) -> _ModelFile:
        if _key(path) not in files:
            files[_key(path)] = _read_model_file(package, path, budget)
        return files[_key(path)]

    root = load(root_path)
    settings, filaments = _bambu_settings(package)
    used: dict = {}
    nodes = points = triangles = 0

    def walk(item: Item, config: dict, path: str, oid: str, matrix: tuple, ids: tuple, trail: tuple, role: str) -> None:
        """Add every mesh under one object. ids: the components on the way there."""
        nonlocal nodes, points, triangles
        here = (_key(path), oid)
        if here in trail:
            raise ImportFileError("The 3MF is damaged: an object contains itself.")
        nodes += 1
        if nodes > MAX_NODES or len(trail) > MAX_DEPTH:
            raise ImportFileError(f"The 3MF repeats or nests too many parts (limits: {MAX_NODES:,} parts, {MAX_DEPTH} levels).")
        source = load(path)
        obj = source.objects.get(oid)
        if obj is None:
            raise ImportFileError(f"The 3MF is damaged: object {_clean(oid, 20)} is missing.")
        if not ids:
            item.name = _clean(config.get("name") or obj.name)
        settings = config.get("parts", {}).get(ids[0] if ids else oid, {})
        subtype = settings.get("subtype", "normal_part")
        role = role or (subtype if subtype != "normal_part" else "") or (obj.type if "support" in obj.type else "")
        if obj.mesh and obj.mesh.tris:
            triangles += obj.mesh.triangles
            points += len(obj.mesh.verts) // 3
            if triangles > MAX_TRIANGLES or points > MAX_TRIANGLES * 3:
                raise ImportFileError(TOO_MANY_TRIANGLES)
            colors, faces = _colors(obj, source.palettes, _filament(settings, config, filaments) if filaments else None)
            name = (obj.name if len(ids) > 1 else "") or settings.get("name") or obj.name
            part_id = _unique("/".join([item.id, *(_clean(i, 20) for i in ids)]), used) if ids else item.id
            item.parts.append(Part(part_id, _clean(name), obj.mesh, matrix, colors, _clean(role, 30), faces))
        for file, child, child_matrix in obj.components:
            walk(item, config, file, child, _compose(child_matrix, matrix), (*ids, child), (*trail, here), role)

    items: list[Item] = []
    for path, oid, matrix, printable in root.items:
        item = Item(_unique(_clean(oid, 20), used), "", matrix, [], printable)
        walk(item, settings.get(oid, {}), path, oid, IDENTITY, (), (), "")
        if item.parts:
            item.name = item.name or item.parts[0].name
            items.append(item)

    if not items:
        raise ImportFileError("The 3MF opened, but there is no shape on its build plate.")
    notes = sorted(set().union(*(f.notes for f in files.values())))
    if any(p.role for i in items for p in i.parts):
        notes.append(
            "Parts with a role (such as negative_part or modifier_part) are slicer helpers, not solid plastic. "
            "They are left out of the item's size and pictures."
        )
    return Model("3mf", root.unit, items, notes)


# --- STL and SCAD ---------------------------------------------------------


def _read_stl_mesh(data: bytes) -> Mesh:
    verts = array.array("d")
    if stl._is_ascii(data):
        try:
            for m in stl.VERTEX_RE.finditer(data):
                verts.extend((float(m[1]), float(m[2]), float(m[3])))
                if len(verts) > MAX_TRIANGLES * 9:
                    break
        except ValueError as exc:
            raise ImportFileError("The STL is damaged: a corner is not a number.") from exc
        if len(verts) > MAX_TRIANGLES * 9:
            raise ImportFileError(TOO_MANY_TRIANGLES)
        if len(verts) % 9:
            raise ImportFileError("The STL is damaged: its last triangle is cut off.")
    else:
        count = struct.unpack_from("<I", data, 80)[0] if len(data) >= 84 else 0
        if not count or len(data) < 84 + count * 50:
            raise ImportFileError("This is not a complete STL file.")
        if count > MAX_TRIANGLES:
            raise ImportFileError(TOO_MANY_TRIANGLES)
        for row in struct.iter_unpack("<12fH", memoryview(data)[84 : 84 + count * 50]):
            verts.extend(row[3:12])
    if not verts:
        raise ImportFileError("The STL has no triangles in it.")
    return Mesh(verts, array.array("I", range(len(verts) // 3)))


def read_stl(data: bytes, name: str) -> Model:
    mesh = _read_stl_mesh(data)
    notes = ["STL files don't store units, so mm is assumed."]
    if max(h - l for h, l in zip(mesh.hi, mesh.lo)) < 3:
        notes.append("It is under 3 mm in every direction, so it was probably saved in inches or meters. Ask the user for one real size.")
    return Model("stl", "not stored (mm assumed)", [Item("1", name, IDENTITY, [Part("1", name, mesh, IDENTITY)])], notes)


def _short_parameters(source: str) -> tuple[list[dict], list[str]]:
    visible = [p.to_dict() for p in params.parse(source) if not p.hidden]
    out = []
    for data in visible[:MAX_PARAMETERS_LISTED]:
        data = {k: _clean(v, 120) if isinstance(v, str) else v for k, v in data.items()}
        for key in ("value", "options"):
            if len(json.dumps(data.get(key))) > 600:
                data[key] = f"(long: {len(data[key])} entries)"
        out.append(data)
    left = len(visible) - len(out)
    return out, [f"{left} more parameters are not listed."] if left else []


def _built(mesh: bytes, name: str) -> Model:
    """What OpenSCAD made: a 3MF, which keeps color(), or an STL."""
    model = read_3mf(mesh) if mesh.startswith(b"PK") else read_stl(mesh, name)
    model.format, model.units = "scad", "millimeter"
    for number, item in enumerate(model.items, 1):
        item.id, item.name = str(number), name
        for i, part in enumerate(item.parts, 1):
            part.id, part.name = item.id if len(item.parts) == 1 else f"{number}/{i}", name
    return model


def read_scad(data: bytes, name: str) -> tuple[Model, bytes]:
    """Build the file and measure the result. Also returns the built mesh."""
    try:
        source = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportFileError("The .scad file is not plain UTF-8 text.") from exc
    problems, _ = rules.check(source, max_chars=None)
    if problems:
        raise ImportFileError("This .scad file can't be built here:\n- " + "\n- ".join(_clean(p, 400) for p in problems[:10]))
    try:
        result = openscad.build(source, "stl", timeout=SCAD_TIMEOUT, also=("3mf",))
    except openscad.BuildError as exc:
        if exc.timed_out:
            raise ImportFileError(
                f"OpenSCAD did not finish this file within {SCAD_TIMEOUT} s. Ask the user to export it as STL or 3MF and import that."
            ) from exc
        said = diagnose.clean_stderr(exc.stderr).splitlines()[:8]
        raise ImportFileError("\n".join([str(exc), *(_clean(s, 300) for s in said)])) from exc
    mesh = result.also.get("3mf") or result.data
    try:
        model = _built(mesh, name)
    except ImportFileError:  # an odd 3MF from an old OpenSCAD; the STL is plainer
        mesh = result.data
        model = _built(mesh, name)
    model.parameters, notes = _short_parameters(source)
    # Unlike check_model, a missing font or variable doesn't stop us: the user
    # wants to know the size of the file as it is.
    if fatal := diagnose.fatal_warnings(result.stderr):
        notes += [f"OpenSCAD: {_clean(w, 300)}" for w in fatal[:5]]
        notes.append("Because of that, the shape may differ from what the author saw.")
    model.notes = [*notes, "Sizes are for the default parameter values."]
    model.build_seconds = result.seconds
    return model, mesh


# --- the report -----------------------------------------------------------


def _r(values) -> list[float]:
    return [round(v, 2) + 0.0 for v in values]  # + 0.0 turns -0.0 into 0.0


def _box(box: tuple[tuple, tuple]) -> dict:
    lo, hi = box
    return {"size": _r(h - l for h, l in zip(hi, lo)), "min": _r(lo), "max": _r(hi)}


def _extras(part: Part, size: list[float]) -> dict:
    out: dict = {}
    if part.colors:
        out["color"] = part.colors[0] if len(part.colors) == 1 else part.colors[:6]
    if part.role:
        out["role"] = part.role
    raw = _r(h - l for h, l in zip(part.mesh.hi, part.mesh.lo))
    if any(abs(a - b) > 0.011 for a, b in zip(raw, size)):
        out["size_before_placing"] = raw  # the file turned or scaled it into place
    return out


def _part_dict(part: Part) -> dict:
    box = _box(_bounds(part.mesh, part.matrix))
    return {"id": part.id, "name": part.name, **box, "triangles": part.mesh.triangles, **_extras(part, box["size"])}


def _item_dict(item: Item, room: int) -> dict:
    own, plate = _box(_item_box(item)), _box(_item_box(item, plate=True))
    out = {"id": item.id, "name": item.name, **own, "triangles": sum(p.mesh.triangles for p in item.parts)}
    if plate != own:
        if plate["size"] == own["size"]:
            del plate["size"]
        out["on_plate"] = plate
    if not item.printable:
        out["printable"] = False
    if len(item.parts) == 1:
        return out | _extras(item.parts[0], own["size"])
    out["parts"] = [_part_dict(p) for p in item.parts[:room]]
    if len(item.parts) > room:
        out["parts_not_listed"] = len(item.parts) - room
    return out


def report(model: Model, only: Item | None = None) -> dict:
    size = _box(_merge([_item_box(i, plate=True) for i in model.items]))["size"]
    out: dict = {
        "format": model.format,
        "file_units": model.units,
        "size_mm": dict(zip("xyz", size)),
        "item_count": len(model.items),
        "triangles": sum(p.mesh.triangles for i in model.items for p in i.parts),
    }
    notes = list(model.notes)
    if len(model.items) > 1:
        notes.append("size_mm covers everything as laid out on the build plate(s), gaps included. Use each item's own size.")
    chosen = [only] if only else model.items[:MAX_ITEMS_LISTED]
    room = MAX_PARTS_LISTED
    out["items"] = []
    for item in chosen:
        out["items"].append(_item_dict(item, room))
        room = max(0, room - len(item.parts))
    if not only and len(model.items) > len(chosen):
        notes.append(f"{len(model.items) - len(chosen)} more items are not listed.")
    if model.parameters is not None:
        out["parameters"] = model.parameters
        out["build_seconds"] = model.build_seconds
    out["notes"] = notes
    return out


def _select(model: Model, wanted: str | None) -> tuple[Item, list[Part]] | None:
    """An item id ("28"), a part id ("28/10"), or a name only one of them has."""
    if not wanted:
        return (model.items[0], model.items[0].solid) if len(model.items) == 1 else None
    wanted = str(wanted).strip()
    for item in model.items:
        if item.id == wanted:
            return item, item.solid
        if parts := [p for p in item.parts if p.id == wanted or p.id.startswith(wanted + "/")]:
            return item, parts
    named = [(i, i.solid) for i in model.items if i.name.lower() == wanted.lower()]
    named = named or [(i, [p]) for i in model.items for p in i.parts if p.name.lower() == wanted.lower()]
    if len(named) == 1:
        return named[0]
    why = f"{len(named)} parts are named {wanted!r}" if named else f"There is no part {wanted!r}"
    ids = ", ".join(f"{i.id} ({i.name})" for i in model.items[:MAX_ITEMS_LISTED])
    raise ImportFileError(f"{_clean(why, 200)}. Use an id: {ids}")


def _slices(selected: tuple[Item, list[Part]] | None, slices: list[dict]) -> list[dict]:
    if not slices:
        return []
    if selected is None:
        raise ImportFileError("This file has several items. Pass part (an id from the report) to say which one to slice.")
    parts = selected[1]
    meshes = [(p.id if len(parts) > 1 else "", _triangles(p.mesh, p.matrix)) for p in parts]
    box = _merge([_bounds(p.mesh, p.matrix) for p in parts])
    return [slicing.cut(meshes, box, s["axis"], s["at"]) for s in slices]


# --- the whole job --------------------------------------------------------


def _read_file(path: str, root: Path | None) -> tuple[Path, bytes]:
    try:
        file = Path(path.strip().strip("'\"")).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise ImportFileError("That is not a usable file path.") from exc
    if root is not None and not file.is_relative_to(root.resolve()):
        raise ImportFileError(f"Over HTTP, only files inside {root.resolve()} can be read. Ask the user to put the file there.")
    fmt = file.suffix.lower().lstrip(".")
    if fmt not in FORMATS:
        raise ImportFileError(f"PrintForge reads .3mf, .stl and .scad files, not {_clean(file.name)!r}.")
    limit = MAX_SCAD_BYTES if fmt == "scad" else MAX_FILE_BYTES
    try:
        found = file.is_file()  # also keeps us away from pipes and devices
        data = b""
        if found:
            with file.open("rb") as handle:
                data = handle.read(limit + 1)
    except (OSError, ValueError) as exc:
        raise ImportFileError(
            f"The computer won't let PrintForge read {file}. Ask the user to copy it to another folder, such as Downloads, and give that path."
        ) from exc
    if not found:
        raise ImportFileError(f"There is no file at {file}. Check the full path with the user.")
    if len(data) > limit:
        raise ImportFileError(f"The file is over {limit // MB} MB, which is too big to read.")
    return file, data


def _load(fmt: str, data: bytes, name: str, saved: dict | None) -> tuple[Model, bytes | None]:
    """The measured model, and the built mesh if OpenSCAD had to run."""
    if fmt == "3mf":
        return read_3mf(data), None
    if fmt == "stl":
        return read_stl(data, name), None
    # Building can take minutes, so a second look reuses the first build.
    if saved and (mesh := workspace.import_mesh(saved["slug"])):
        model, before = _built(mesh, name), saved.get("measurements", {})
        model.parameters, model.build_seconds = before.get("parameters", []), before.get("build_seconds")
        model.notes = list(before.get("notes", []))
        return model, None
    return read_scad(data, name)


def run(
    path: str,
    name: str | None = None,
    part: str | None = None,
    slices: list[dict] | None = None,
    root: Path | None = None,
    pictures: bool = True,
) -> tuple[dict, bytes | None]:
    """Read, measure and store one file. Returns (report, STL for pictures).

    root limits which files may be read (used when serving over HTTP)."""
    slices = slices or []
    if len(slices) > MAX_SLICES:
        raise ImportFileError(f"Ask for at most {MAX_SLICES} slices at a time.")
    file, data = _read_file(path, root)
    label = _clean(name or file.stem.removeprefix("imported-")) or "file"
    digest = hashlib.sha256(data).hexdigest()
    saved = workspace.find_import(label, digest)
    model, built = _load(file.suffix.lower()[1:], data, label, saved)

    # Save before looking at part and slices, so a typo there doesn't cost a rebuild.
    if saved is None:
        saved = workspace.save_import(label, file, data, digest, report(model), built)
    selected = _select(model, part)
    out = {"file": file.name, "library_name": saved["slug"], "saved_copy": str(workspace.import_file_path(saved))}
    out |= report(model, only=selected[0] if part and selected else None)
    if cuts := _slices(selected, slices):
        out["slices"] = cuts
    if not pictures:
        return out, None

    if selected:
        triangles = [t for p in selected[1] for t in _triangles(p.mesh, p.matrix)]
    else:
        triangles = [t for i in model.items for p in i.solid for t in _triangles(p.mesh, _compose(p.matrix, i.matrix))]
        out["notes"].append("The picture shows every item where it sits on the build plate(s). Pass part to see one up close.")
    if len(triangles) > MAX_PICTURE_TRIANGLES:
        out["notes"].append("There are too many triangles to draw a picture.")
        return out, None
    return out, colormesh.to_stl([colormesh.Part("", None, triangles)])


def load_parts(slug: str) -> list[colormesh.Part]:
    """A stored import as colored triangles, placed as on its build plate."""
    meta = workspace.load_meta(slug)
    if meta.get("kind") != "imported":
        raise ImportFileError(f"{slug!r} is not an imported file.")
    path = workspace.import_file_path(meta)
    if not path.is_file():
        raise ImportFileError(f"The stored copy of {slug!r} is gone.")
    model, _ = _load(path.suffix.lower()[1:], path.read_bytes(), meta["name"], meta)
    out = []
    names = [i.name for i in model.items]
    for item in model.items:
        # Slicers call many objects "Part 1"; the id tells those apart.
        label = item.name if names.count(item.name) == 1 else f"{item.name} ({item.id})"
        for part in item.solid:
            name = part.name if part.name == item.name else f"{item.name}: {part.name}"
            triangles = _triangles(part.mesh, _compose(part.matrix, item.matrix))
            if part.face_colors is None:
                out.append(colormesh.Part(name, part.colors[0] if part.colors else None, triangles, item=label))
                continue
            by_color: dict = {}
            for color, triangle in zip(part.face_colors, triangles):
                by_color.setdefault(color, []).append(triangle)
            out += [colormesh.Part(name, color, group, item=label) for color, group in by_color.items()]
    return out


def to_json(data: dict) -> str:
    """JSON with one item, part or outline per line: easy to read, few tokens."""

    def dump(value) -> str:
        return json.dumps(value, ensure_ascii=False)

    def rows(key: str, values: list, pad: str) -> str:
        return f"{dump(key)}: [\n" + ",\n".join(pad + row(v, pad) for v in values) + "]"

    def row(value: dict, pad: str) -> str:
        nested = next((k for k in ("parts", "outlines") if value.get(k)), None)
        if not nested:
            return dump(value)
        head = dump({k: v for k, v in value.items() if k != nested})[:-1]
        return f"{head}, {rows(nested, value[nested], pad + '  ')}}}"

    return "{" + ",\n".join(
        rows(k, v, "  ") if isinstance(v, list) and v and isinstance(v[0], dict) else f"{dump(k)}: {dump(v)}"
        for k, v in data.items()
    ) + "}"
