"""A space: several prints placed together, exported as one.

compose() writes one self-contained .scad. Each print becomes a module of its
own, so names never clash, and its parameters move to the top with the print's
name in front, so OpenSCAD and MakerWorld still show every slider:

    /* [Name plate: Size] */
    name_plate_width = 72; // [40:100]
    module part_name_plate(width = name_plate_width) { ...the print's code... }
    translate([10, 0, 5]) rotate([0, 0, 90]) part_name_plate();

An object is {slug, values, colors, item, x, y, z, rx, ry, rz}. Position and
turn are what OpenSCAD's translate() and rotate() take, around the print's own
origin, so the page and the file always agree."""

from __future__ import annotations

import itertools
import json
import math
import re
import shutil
import threading
import time

from . import check as check_mod
from . import colormesh, importer, library, openscad, params, rules, workspace
from .scadtext import strip_code

MAX_OBJECTS = 50
BESIDE = 10  # mm between prints that were not given a place
MAX_MESH_TRIANGLES = 60_000  # an imported mesh written into the .scad as a polyhedron
HEADER_RE = re.compile(r"^//\s*(title|description|tags):.*$", re.IGNORECASE)


class SpaceError(ValueError):
    """The message is for the user."""


def clean(objects, empty: bool = False) -> list[dict]:
    """Check what the page sent, and keep only what a space stores."""
    if objects == [] and empty:
        return []
    if not isinstance(objects, list) or not objects:
        raise SpaceError("Add at least one print first.")
    if len(objects) > MAX_OBJECTS:
        raise SpaceError(f"A space holds up to {MAX_OBJECTS} prints.")
    out = []
    for raw in objects:
        slug = workspace.slugify(str(raw.get("slug") or "")) if isinstance(raw, dict) else ""
        if not slug or not library.exists(slug):
            raise SpaceError(f"The print {slug or '?'!r} is not in your library any more. Take it out of the space first.")
        one = {"slug": slug, "values": dict(raw.get("values") or {}), "colors": dict(raw.get("colors") or {})}
        if raw.get("item"):
            one["item"] = str(raw["item"])
        for key in ("x", "y", "z", "rx", "ry", "rz"):
            try:
                number = float(raw.get(key) or 0)
            except (TypeError, ValueError):
                number = math.nan
            if not math.isfinite(number) or abs(number) > 100_000:
                raise SpaceError(f"{slug}: {key} is not a usable number.")
            one[key] = round(number, 4)
        out.append(one)
    return out


def _title(slug: str) -> str:
    """The print's name, safe inside a comment."""
    name = workspace.load_meta(slug).get("name", slug)
    return " ".join(re.sub(r"[\[\]*/\\]", " ", str(name)).split()) or slug


def _swap_colors(source: str, colors: dict) -> tuple[str, str | None]:
    """Put picked colors into the code. Returns (code, color for the whole print)."""
    whole = colors.get("") if not re.search(r"\bcolor\s*\(", strip_code(source)[0]) else None
    swap = {k.upper(): colormesh.normal_hex(v) for k, v in colors.items() if k}
    source = re.sub(r'"(#[0-9a-fA-F]{6})"', lambda m: f'"{swap.get(m.group(1).upper()) or m.group(1)}"', source)
    return source, colormesh.normal_hex(whole)


def _model(one: dict, title: str, prefix: str) -> tuple[list[str], list[str], str]:
    """(parameter lines, module arguments, module body) of one print."""
    source = workspace.load_source(one["slug"]) or ""
    try:
        source = params.apply_values(source, one["values"])
    except params.ParamError as exc:
        raise SpaceError(f"{title}: {exc}") from exc
    lines = source.splitlines()
    top, args, group = [], [], None
    for p in params.parse(source):
        if p.hidden:
            continue
        if p.group != group:
            group = p.group
            top += ["", f"/* [{title}{'' if group == 'Parameters' else f': {group}'}] */"]
        if p.label:
            top.append(f"// {p.label}")
        top.append(prefix + lines[p.line - 1].strip())
        args.append(f"{p.name} = {prefix}{p.name}")
        lines[p.line - 1] = ""
    body = "\n".join(ln for ln in lines if not HEADER_RE.match(ln)).strip("\n")
    return top, args, re.sub(r"\n{3,}", "\n\n", body)


def _polyhedron(parts: list[colormesh.Part]) -> str:
    out = []
    for part in parts:
        index, faces = {}, []
        for triangle in part.triangles:
            # OpenSCAD wants each face clockwise from outside; mesh files are the other way round.
            face = [index.setdefault(tuple(round(c, 4) for c in p), len(index)) for p in reversed(triangle)]
            if len(set(face)) == 3:
                faces.append(face)
        points = ",".join(f"[{','.join(params.format_number(c) for c in p)}]" for p in index)
        shape = f"polyhedron(points = [{points}], faces = {str(faces).replace(' ', '')}, convexity = 10);"
        out.append(f'  color("{part.color}") {shape}' if part.color else f"  {shape}")
    return "\n".join(out)


def _imported_parts(one: dict) -> list[colormesh.Part]:
    try:
        parts = importer.load_parts(one["slug"])
    except importer.ImportFileError as exc:
        raise SpaceError(str(exc)) from exc
    if one.get("item"):
        parts = [p for p in parts if p.item == one["item"]]
    return colormesh.recolor(parts, one["colors"])


def _place(one: dict) -> str:
    def vector(*keys: str) -> str:
        return f"[{', '.join(params.format_number(one[k]) for k in keys)}]"

    turn = f"rotate({vector('rx', 'ry', 'rz')}) " if any(one[k] for k in ("rx", "ry", "rz")) else ""
    return f"translate({vector('x', 'y', 'z')}) {turn}"


def compose(name: str, objects: list[dict]) -> str:
    """One .scad for the whole space. objects come from clean()."""
    top, modules, calls, modules_by_key, used = [], [], [], {}, set()
    for one in objects:
        slug, title = one["slug"], _title(one["slug"])
        key = repr((slug, sorted(one["values"].items(), key=str), sorted(one["colors"].items()), one.get("item")))
        if key not in modules_by_key:  # the same print twice shares its sliders
            base = re.sub(r"\W", "_", slug.split(".")[-1])
            base = base if base[0].isalpha() else f"n{base}"
            prefix, n = f"{base}_", 1
            while any(p.startswith(prefix) or prefix.startswith(p) for p in used):
                n += 1
                prefix = f"{base}{n}_"
            used.add(prefix)
            title = title if n == 1 else f"{title} {n}"
            whole = None
            if workspace.load_meta(slug).get("kind") == "imported":
                parts = _imported_parts(one)
                if (count := sum(len(p.triangles) for p in parts)) > MAX_MESH_TRIANGLES:
                    raise SpaceError(
                        f"{title} has {count:,} triangles, which is too many to write into an OpenSCAD file. "
                        "Export STL or 3MF instead, or pick a single object of it."
                    )
                lines, args, body = [], [], _polyhedron(parts)
            else:
                lines, args, body = _model(one, title, prefix)
                body, whole = _swap_colors(body, one["colors"])
                lines = _swap_colors("\n".join(lines), one["colors"])[0].split("\n") if lines else []
            top += lines
            module = f"part_{prefix[:-1]}"
            modules.append(f"// {title}\nmodule {module}({', '.join(args)}) {{\n{body}\n}}")
            modules_by_key[key] = (f'color("{whole}") ' if whole else "") + f"{module}();"
        calls.append(_place(one) + modules_by_key[key])
    title = " ".join(str(name).split()) or "Space"
    names = ", ".join(dict.fromkeys(_title(o["slug"]) for o in objects))
    head = [f"// title: {title}", f"// description: {len(objects)} prints placed together: {names}"[:200]]
    return "\n".join([*head, *top, "", "/* [Hidden] */", "", "\n\n".join(modules), "", *calls]) + "\n"


# ---- as a mesh -----------------------------------------------------------


def _matrix(one: dict) -> list[list[float]]:
    """OpenSCAD's rotate([x, y, z]): around x first, then y, then z."""
    (sx, cx), (sy, cy), (sz, cz) = ((math.sin(math.radians(one[k])), math.cos(math.radians(one[k]))) for k in ("rx", "ry", "rz"))
    return [
        [cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx, one["x"]],
        [sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx, one["y"]],
        [-sy, cy * sx, cy * cx, one["z"]],
    ]


def mesh_parts(objects: list[dict]) -> list[colormesh.Part]:
    """Every print built by itself and put in its place, not joined."""
    out = []
    for one in objects:
        title = _title(one["slug"])
        if workspace.load_meta(one["slug"]).get("kind") == "imported":
            parts = _imported_parts(one)
        else:
            report = check_mod.check(workspace.load_source(one["slug"]) or "", one["values"], review=False)
            if not report.ok:
                raise SpaceError(f"{title} doesn't build: {report.problems[0]}")
            parts = colormesh.recolor(colormesh.read(report.mesh_3mf), one["colors"])
        m = _matrix(one)
        for part in parts:
            triangles = [tuple(tuple(r[0] * p[0] + r[1] * p[1] + r[2] * p[2] + r[3] for r in m) for p in t) for t in part.triangles]
            out.append(colormesh.Part(title, part.color, triangles))
    return out


def _numbers(value, what: str) -> list[float]:
    try:
        x, y, z = (float(v) for v in value)
    except (TypeError, ValueError):
        raise SpaceError(f"{what} must be three numbers, like [10, 0, 5].") from None
    return [x, y, z]


def settle(entries: list[dict]) -> tuple[list[dict], list[dict]]:
    """Turn an AI's placements into a space's objects, and say where each ended up.

    An entry is {print, turn, values, colors, item} with one of: at (middle of the
    footprint and lowest point), offset (moves the print's own origin, like
    translate()), or on (an earlier print to stand on). None of them: beside the rest."""
    if not isinstance(entries, list) or not entries:
        raise SpaceError("List at least one print.")
    if len(entries) > MAX_OBJECTS:
        raise SpaceError(f"A space holds up to {MAX_OBJECTS} prints.")
    objects, boxes, slugs = [], [], []
    for entry in entries:
        slug = workspace.slugify(str(entry.get("print") or "")) if isinstance(entry, dict) else ""
        if not slug or not library.exists(slug):
            raise SpaceError(f"There is no saved print named {str(entry.get('print') if isinstance(entry, dict) else entry)!r}. find_prints lists them.")
        if "space" in workspace.load_meta(slug):
            raise SpaceError(f"{_title(slug)} is a space itself. List the prints that are in it instead.")
        ways = [k for k in ("at", "offset", "on") if entry.get(k) is not None]
        if len(ways) > 1:
            raise SpaceError(f"{_title(slug)}: use only one of at, offset and on.")
        turn = dict(zip(("rx", "ry", "rz"), _numbers(entry.get("turn") or [0, 0, 0], "turn")))
        one = clean([{**{k: entry[k] for k in ("values", "colors", "item") if entry.get(k)}, "slug": slug, **turn}])[0]
        parts = mesh_parts([one])
        if not parts:
            raise SpaceError(f"{_title(slug)} has no part named {one.get('item')!r}.")
        lo, hi = colormesh.bounds(parts)
        middle = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]]
        if "offset" in ways:
            move = _numbers(entry["offset"], "offset")
        else:
            if "at" in ways:
                target = _numbers(entry["at"], "at")
            elif "on" in ways:
                base = workspace.slugify(str(entry["on"]))
                if base not in slugs:
                    raise SpaceError(f"{_title(slug)}: `on` must name a print earlier in the list, not {entry['on']!r}.")
                b = boxes[len(slugs) - 1 - slugs[::-1].index(base)]
                target = [(b["min"][0] + b["max"][0]) / 2, (b["min"][1] + b["max"][1]) / 2, b["max"][2]]
            elif boxes:
                target = [max(b["max"][0] for b in boxes) + BESIDE + (hi[0] - lo[0]) / 2, 0, 0]
            else:
                target = [0, 0, 0]
            move = [t - m for t, m in zip(target, middle)]
        one |= {k: round(v, 3) + 0.0 for k, v in zip("xyz", move)}
        objects.append(one)
        slugs.append(slug)
        boxes.append({"min": [round(a + m, 2) + 0.0 for a, m in zip(lo, move)], "max": [round(a + m, 2) + 0.0 for a, m in zip(hi, move)]})
    return clean(objects), boxes


def export(name: str, objects: list[dict], fmt: str) -> tuple[bytes, str]:
    """(file, note). OpenSCAD joins everything into one clean solid. If a print
    is too detailed for that, the pieces are placed but not joined."""
    try:
        source = compose(name, objects)
        if fmt == "scad":
            return source.encode("utf8"), ""
        if fmt == "3mf":
            return colormesh.print_3mf(source, name), ""
        return openscad.build(source, "stl").data, ""
    except (SpaceError, openscad.BuildError) as exc:
        if fmt == "scad":
            raise SpaceError(str(exc)) from exc
        parts = mesh_parts(objects)  # says which print is at fault, if one is
    note = "One print was too detailed to join in OpenSCAD, so the pieces are placed but not merged. Slicers usually handle that."
    return (colormesh.write(parts, name) if fmt == "3mf" else colormesh.to_stl(parts)), note


def save(name: str, objects: list[dict], replacing: str = "") -> str:
    """Store a space in the library, where it can be opened and changed again. It
    keeps its own copy of every print in it, so changing one never touches the other."""
    slug = workspace.slugify(name)
    if slug != replacing and library.exists(slug):
        raise SpaceError(f"You already have a print named “{name}”. Pick another name.")
    if replacing and slug == replacing and "space" not in workspace.load_meta(slug):
        raise SpaceError(f"“{name}” is a single print. Pick another name for the space.")
    if any(o["slug"] == slug for o in objects):
        raise SpaceError("A space can't contain itself. Pick another name.")
    try:
        source = compose(name, objects) if objects else f"// title: {' '.join(name.split())}\n// description: An empty space\n"
    except SpaceError:
        mesh_parts(objects)  # a broken print stops the save; a heavy one only costs the .scad
        source = "// This space has a print that is too detailed for an OpenSCAD file.\n// Export it as STL or 3MF from the PrintForge page.\n"
    workspace.save_model(name, source, space=objects)
    objects = own(slug)
    out = workspace.model_dir(slug) / "exports"
    out.mkdir(exist_ok=True)
    for fmt in ("scad", "stl", "3mf"):
        path = out / f"{slug}.{fmt}"
        try:
            if not objects:
                raise SpaceError("nothing to print yet")
            path.write_bytes(export(name, objects, fmt)[0])
        except SpaceError:
            path.unlink(missing_ok=True)
    return slug


# ---- a space's own copies ------------------------------------------------


def _shape(slug: str) -> tuple:
    """What makes two copies of a print the same: its file and its colors."""
    meta, folder = workspace.load_meta(slug), workspace.locate(slug)
    file = folder / (meta["file"] if meta.get("kind") == "imported" else f"{folder.name}.scad")
    return file.suffix, file.read_bytes() if file.is_file() else b"", meta.get("colors") or {}


_copying = threading.Lock()


def add_copy(space: str, slug: str) -> str:
    """Copy a print into a space, and return the copy's name, like "desk-set.cup".
    An untouched copy that is already there is used again."""
    if slug.startswith(f"{space}."):
        return slug
    with _copying:
        return _copy(space, slug)


def _copy(space: str, slug: str) -> str:
    base = slug.split(".")[-1]
    for n in itertools.count(1):
        name = base if n == 1 else f"{base}-{n}"
        copy, target = f"{space}.{name}", workspace.locate(space) / workspace.OBJECTS / name
        if workspace.is_print(target):
            if _shape(slug) == _shape(copy):
                return copy
        elif not target.exists():
            break
    folder, meta = workspace.locate(slug), dict(workspace.load_meta(slug))
    for key in ("space", "thumb_version", "trashed_from"):
        meta.pop(key, None)
    target.mkdir(parents=True)
    for file in folder.iterdir():
        if file.is_file() and file.name not in ("meta.json", library.THUMB):
            shutil.copyfile(file, target / (f"{name}.scad" if file.name == f"{folder.name}.scad" else file.name))
    if (source := target / f"{name}.scad").is_file() and meta.get("kind") != "imported":
        (target / "versions").mkdir()
        shutil.copyfile(source, target / "versions" / "001.scad")
        meta["version"] = 1
    workspace._write_json(target / "meta.json", {**meta, "slug": copy, "copied_from": slug})  # last: now it counts as a print
    return copy


def own(slug: str) -> list[dict]:
    """A space's objects, each with a copy of its own. Spaces from before 0.4 get theirs here."""
    objects = workspace.load_meta(slug).get("space") or []
    owned = [{**o, "slug": add_copy(slug, o["slug"])} if library.exists(o["slug"]) else o for o in objects]
    if owned != objects:
        library.update_meta(slug, space=owned)
    return owned


def refresh(copy: str) -> None:
    """One of a space's copies has new code: write the space's own files again."""
    slug = copy.split(".")[0]
    objects = own(slug)
    for one in objects:
        known = {p.name for p in params.parse(workspace.load_source(one["slug"]) or "")}
        one["values"] = {k: v for k, v in one["values"].items() if k in known}
    save(workspace.load_meta(slug).get("name", slug), objects, slug)


def free_name(name: str) -> str:
    """The name, or "name 2" and so on if it is taken."""
    name = " ".join(name.split())[:50] or "Space"
    return next(n for i in itertools.count(1) if not workspace.locate(n := name if i == 1 else f"{name} {i}").exists())


def rename(slug: str, name: str) -> str:
    """Give a space another name. Its folder and files follow."""
    name = " ".join(str(name).split())[:60]
    if not name:
        raise SpaceError("Give it a name.")
    meta = workspace.load_meta(slug) if library.exists(slug) else {}
    if "space" not in meta:
        raise SpaceError("Only spaces can be renamed here.")
    new, folder = workspace.slugify(name), workspace.locate(slug)
    if new != slug:
        target = folder.with_name(new)
        if library.exists(new) or target.exists():
            raise SpaceError(f"You already have something named “{name}”. Pick another name.")
        folder.rename(target)
        folder = target
        for file in [folder / f"{slug}.scad", *(folder / "exports").glob(f"{slug}.*")]:
            if file.is_file():
                file.rename(file.with_name(new + file.suffix))
        for copy in (folder / workspace.OBJECTS).glob("*/meta.json"):
            workspace._write_json(copy, {**json.loads(copy.read_text(encoding="utf8")), "slug": f"{new}.{copy.parent.name}"})
        for one in meta["space"]:
            if one["slug"].startswith(f"{slug}."):
                one["slug"] = f"{new}.{one['slug'].split('.')[1]}"
    for file in (folder / f"{new}.scad", folder / "exports" / f"{new}.scad"):
        if file.is_file():
            file.write_text(re.sub(r"\A// title: .*", lambda _: f"// title: {name}", file.read_text(encoding="utf8")), encoding="utf8")
    workspace._write_json(folder / "meta.json", {**meta, "name": name, "slug": new, "updated": time.time()})
    return new


def is_heavy(source: str) -> bool:
    """Too long for the normal check, because a mesh is written into it."""
    return len(source) > rules.MAX_SOURCE_CHARS
