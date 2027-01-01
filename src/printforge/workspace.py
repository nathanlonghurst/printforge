"""Where models live on disk: one folder per model under PRINTFORGE_HOME
(default ~/PrintForge), at the top or inside folders the user made to sort
them. A folder with a meta.json is a print; any other folder is for sorting.
A print's name is unique across all of them, so moving one never breaks a link. The viewer and the MCP tools share these files, so a
note the user sends from the browser is waiting when the AI asks for it."""

import itertools
import json
import os
import re
import time
from pathlib import Path

MAX_DEPTH = 5  # folders inside folders
OBJECTS = "objects"  # in a space's folder: its own copies of the prints in it
COPY_RE = re.compile(r"([a-z0-9-]+)\.([a-z0-9-]+)")  # "desk-set.cup": the copy of cup in the space desk-set
SLUG_RE = re.compile(r"[^a-z0-9]+")
BUILT_MESH = "built.mesh"  # 3MF or STL, whichever OpenSCAD could write


def home() -> Path:
    root = Path(os.environ.get("PRINTFORGE_HOME") or Path.home() / "PrintForge").expanduser()
    root.mkdir(parents=True, exist_ok=True)
    return root


def slugify(name: str) -> str:
    if (copy := COPY_RE.fullmatch(name or "")) and is_print(locate(copy[1]) / OBJECTS / copy[2]):
        return name
    slug = SLUG_RE.sub("-", (name or "").strip().lower()).strip("-")[:60].strip("-")
    return slug or "model"


def is_print(folder: Path) -> bool:
    return (folder / "meta.json").is_file()


def walk() -> tuple[list[Path], list[Path]]:
    """(prints, folders) under home, sorted by name. Reads the disk each time,
    so what the user moves in Finder shows up too."""
    prints, folders = [], []

    def visit(parent: Path, depth: int) -> None:
        try:
            children = sorted((c for c in parent.iterdir() if not c.name.startswith(".")), key=lambda c: c.name.lower())
        except OSError:
            return
        for child in children:
            if child.is_symlink() or not child.is_dir():
                continue
            if is_print(child):
                prints.append(child)
            elif depth <= MAX_DEPTH:
                folders.append(child)
                visit(child, depth + 1)

    visit(home(), 1)
    return prints, folders


def locate(slug: str) -> Path:
    """Where a print is, or where a new one would go. Creates nothing."""
    slug = slugify(slug)
    if "." in slug:
        space, copy = slug.split(".")
        return locate(space) / OBJECTS / copy
    top = home() / slug
    if is_print(top):
        return top
    if found := next((p for p in walk()[0] if p.name == slug), None):
        return found
    # A sorting folder may already have this name: the print goes inside it.
    return top / slug if top.is_dir() and any(top.iterdir()) else top


def model_dir(slug: str) -> Path:
    path = locate(slug)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf8")
    tmp.replace(path)


def save_model(name: str, source: str, space: list | None = None, slug: str = "") -> str:
    """Store the latest source (and keep every version). Returns the slug.
    space: the placed prints this source was made from (see space.py). New code
    from anywhere else no longer matches them, so they are dropped.
    slug: save here instead of under the name, for a space's own copy."""
    slug = slug or slugify(name)
    if load_meta(slug).get("kind") == "imported":
        raise ValueError(f"{name!r} is a file the user imported. Save your model under another name.")
    folder = model_dir(slug)
    versions = folder / "versions"
    versions.mkdir(exist_ok=True)
    count = len(list(versions.glob("*.scad"))) + 1
    (versions / f"{count:03d}.scad").write_text(source, encoding="utf8")
    (folder / f"{folder.name}.scad").write_text(source, encoding="utf8")
    meta = load_meta(slug)
    meta.update({"name": name, "slug": slug, "version": count, "updated": time.time()})
    meta.pop("space", None)
    if space is not None:
        meta["space"] = space
    _write_json(folder / "meta.json", meta)
    return slug


def _import_slugs(name: str):
    """Folder names an import may use, best first. The prefix keeps imported
    files apart from models designed here; the number keeps two different
    files with one name apart."""
    base = slugify("imported-" + slugify(name).removeprefix("imported-"))
    yield base
    for n in itertools.count(2):
        yield f"{base[:55].rstrip('-')}-{n}"


def _is_free(folder: Path) -> bool:
    return not folder.exists() or (folder.is_dir() and not any(folder.iterdir()))


def find_import(name: str, digest: str) -> dict | None:
    """The meta of this exact file if it was imported under this name before."""
    for slug in _import_slugs(name):
        if _is_free(locate(slug)):
            return None
        try:
            meta = load_meta(slug)
        except (OSError, ValueError):
            continue
        if meta.get("kind") == "imported" and meta.get("sha256") == digest and import_file_path(meta).is_file():
            return meta


def save_import(name: str, source: Path, data: bytes, digest: str, measurements: dict, mesh: bytes | None = None) -> dict:
    """Keep a copy of a file the user already had. Never touches a folder that
    has anything in it. mesh is what OpenSCAD built from a .scad, kept so
    looking at the file again doesn't rebuild it."""
    slug = next(s for s in _import_slugs(name) if _is_free(locate(s)))
    folder = model_dir(slug)
    file = slug + source.suffix.lower()
    (folder / file).write_bytes(data)
    if mesh is not None:
        (folder / BUILT_MESH).write_bytes(mesh)
    meta = {
        "name": name,
        "slug": slug,
        "version": 1,
        "updated": time.time(),
        "kind": "imported",
        "file": file,
        "original_name": source.name,
        "sha256": digest,
        "size_mm": measurements["size_mm"],
        "measurements": measurements,
    }
    _write_json(folder / "meta.json", meta)
    return meta


def import_file_path(meta: dict) -> Path:
    return locate(meta["slug"]) / meta["file"]


def import_mesh(slug: str) -> bytes | None:
    path = locate(slug) / BUILT_MESH
    return path.read_bytes() if path.is_file() else None


def load_meta(slug: str) -> dict:
    path = locate(slug) / "meta.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf8"))
    return {}


def load_source(slug: str) -> str | None:
    folder = locate(slug)
    path = folder / f"{folder.name}.scad"
    return path.read_text(encoding="utf8") if path.exists() else None


def list_models() -> list[dict]:
    out = []
    seen = set()
    for folder in sorted(walk()[0], key=lambda p: len(p.parts)):  # like locate(): the top one wins
        if folder.name in seen:
            continue
        seen.add(folder.name)
        try:
            out.append(json.loads((folder / "meta.json").read_text(encoding="utf8")))
        except (OSError, json.JSONDecodeError):
            continue
    return sorted(out, key=lambda m: m.get("updated", 0), reverse=True)
