"""The print library: list, search, picture, sort into folders, trash and restore.

Everything lives in the model folders workspace.py makes. Removing a model
moves its folder to PRINTFORGE_HOME/.trash, so it can always be put back."""

from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path

from . import workspace

HEADER_RE = re.compile(r"^//\s*(title|description|tags):\s*(.+?)\s*$", re.IGNORECASE)
COMMENT_RE = re.compile(r"^//\s?(.*)$")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
THUMB = "thumb.png"


def _folder(slug: str) -> Path | None:
    """The model's folder, without creating it the way workspace.model_dir does."""
    path = workspace.locate(slug)
    return path if workspace.is_print(path) else None


def exists(slug: str) -> bool:
    return _folder(slug) is not None


def _describe(source: str) -> dict:
    """description and tags from the header lines; without a description line,
    the first sentence of the opening comment."""
    found = {}
    opening = []
    for line in source.splitlines()[:12]:
        if m := HEADER_RE.match(line):
            found[m.group(1).lower()] = m.group(2)
        elif (m := COMMENT_RE.match(line)) and not found:
            opening.append(m.group(1).strip())
        elif not found:
            break
    text = found.get("description") or re.split(r"(?<=[.!?])\s", " ".join(opening).strip())[0]
    return {"description": text[:200], "tags": [t.strip() for t in found.get("tags", "").split(",") if t.strip()]}


def thumb_path(slug: str) -> Path | None:
    """The saved picture, if it still shows the current version."""
    folder = _folder(slug)
    if folder is None or not (folder / THUMB).is_file():
        return None
    try:
        meta = json.loads((folder / "meta.json").read_text(encoding="utf8"))
    except (OSError, json.JSONDecodeError):
        return None
    return folder / THUMB if meta.get("thumb_version") == meta.get("version", 1) else None


def save_thumb(slug: str, png: bytes, version) -> bool:
    folder = _folder(slug)
    if folder is None or not png.startswith(PNG_MAGIC):
        return False
    meta = workspace.load_meta(slug)
    if version != meta.get("version", 1):
        return False  # the model changed while the browser was drawing the old one
    (folder / THUMB).write_bytes(png)
    update_meta(slug, thumb_version=version)
    return True


def update_meta(slug: str, **changes) -> dict:
    meta = workspace.load_meta(slug)
    meta.update(changes)
    workspace._write_json(workspace.model_dir(slug) / "meta.json", meta)
    return meta


def entries() -> list[dict]:
    """Every saved model, newest first, with what the library page shows."""
    out = []
    for meta in workspace.list_models():
        slug = meta.get("slug")
        folder = _folder(slug) if slug else None
        if folder is None:
            continue
        imported = meta.get("kind") == "imported"
        source = "" if imported else (workspace.load_source(slug) or "")
        about = _describe(source)
        lead, colon, rest = about["description"].partition(": ")
        if colon and lead.lower() == str(meta.get("name", "")).lower():
            about["description"] = rest[:1].upper() + rest[1:]
        out.append({
            "slug": slug,
            "name": meta.get("name", slug),
            "kind": "imported" if imported else "space" if "space" in meta else "model",
            "description": meta.get("description") or about["description"],
            "tags": meta.get("tags") or about["tags"],
            "version": meta.get("version", 1),
            "updated": meta.get("updated", 0),
            "size_mm": meta.get("size_mm"),
            "file": meta.get("file"),
            "colors": meta.get("colors") or {},
            "has_thumb": thumb_path(slug) is not None,
            "folder": folder_of(folder),
            "files": sorted(str(p) for p in (folder / "exports").glob("*") if p.is_file()),
        })
    return out


def search(query: str = "") -> list[dict]:
    """Models whose name, tags or description contain every word."""
    words = query.lower().split()
    found = []
    for item in entries():
        text = " ".join([item["name"], item["slug"], item["description"], *item["tags"], item["kind"], item["folder"]]).lower()
        if all(w in text for w in words):
            found.append(item)
    return found


def save_print_files(slug: str, stl: bytes | None = None) -> list[str]:
    """Write <model>/exports/<slug>.scad, .stl and .3mf for the saved version,
    with the colors the user picked. stl: the mesh, if it was just built."""
    from . import colormesh, openscad

    source = workspace.load_source(slug)
    if source is None:
        return []
    meta = workspace.load_meta(slug)
    out = workspace.model_dir(slug) / "exports"
    out.mkdir(exist_ok=True)
    files = {
        "scad": source.encode("utf8"),
        "stl": stl or openscad.build(source, "stl").data,
        "3mf": colormesh.print_3mf(source, meta.get("name", slug), meta.get("colors")),
    }
    for fmt, data in files.items():
        (out / f"{slug}.{fmt}").write_bytes(data)
    return [str(out / f"{slug}.{fmt}") for fmt in files]


def _trash() -> Path:
    path = workspace.home() / ".trash"
    path.mkdir(exist_ok=True)
    return path


def trash(slug: str) -> str | None:
    """Move a model to the trash. Returns the id restore() needs."""
    folder = _folder(slug)
    if folder is None or "." in slug:  # a space's own copy leaves with its space
        return None
    trash_id = f"{folder.name}.{int(time.time() * 1000)}"
    update_meta(slug, trashed_from=folder_of(folder))
    shutil.move(str(folder), str(_trash() / trash_id))
    return trash_id


def trashed() -> list[dict]:
    """What is in the trash, newest first."""
    found = []
    for path in _trash().iterdir():
        slug, _, stamp = path.name.rpartition(".")
        if not slug or not stamp.isdigit() or not path.is_dir():
            continue
        try:
            name = json.loads((path / "meta.json").read_text(encoding="utf8")).get("name") or slug
        except (OSError, ValueError):
            name = slug
        found.append({"id": path.name, "name": name, "deleted": int(stamp) / 1000})
    return sorted(found, key=lambda one: one["deleted"], reverse=True)


def restore(trash_id: str) -> str | None:
    """Put a model back. None if it is gone or its name is taken again."""
    if not re.fullmatch(r"[a-z0-9-]+\.\d+", trash_id):
        return None
    source = _trash() / trash_id
    slug = trash_id.rsplit(".", 1)[0]
    if not source.is_dir() or exists(slug):
        return None
    try:
        parent = _resolve(json.loads((source / "meta.json").read_text(encoding="utf8")).get("trashed_from") or "")
        parent.mkdir(parents=True, exist_ok=True)  # its folder may be gone by now
    except (OSError, ValueError):
        parent = workspace.home()
    target = parent / slug
    if target.exists():
        return None
    shutil.move(str(source), str(target))
    return slug


# ---- folders -------------------------------------------------------------
# A folder is written as its path inside the PrintForge folder, with "/"
# between levels: "" is the top, "Gifts/Robin" is two levels down.

BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.IGNORECASE)  # Windows can't make these


class FolderError(ValueError):
    """The message is for the user."""


def folder_of(path: Path) -> str:
    """The folder a print sits in."""
    parent = path.parent.relative_to(workspace.home())
    return "" if parent == Path(".") else parent.as_posix()


def short_home() -> str:
    """The PrintForge folder as people write it: ~/PrintForge."""
    home = workspace.home()
    return f"~/{home.relative_to(Path.home()).as_posix()}" if home.is_relative_to(Path.home()) else str(home)


def folders() -> list[str]:
    return [p.relative_to(workspace.home()).as_posix() for p in workspace.walk()[1]]


def _clean_name(name: str) -> str:
    name = " ".join(str(name).split())
    if not name:
        raise FolderError("Give the folder a name.")
    if len(name) > 60:
        raise FolderError("That name is too long. Use 60 letters or fewer.")
    if name[0] == "." or name[-1] == "." or BAD_CHARS.search(name) or RESERVED.fullmatch(name):
        raise FolderError('A folder name can\'t start or end with a dot, or use any of \\ / : * ? " < > |')
    return name


def _resolve(folder: str) -> Path:
    """The real path of a folder that may not exist. Never leaves home."""
    path = workspace.home()
    for name in [n for n in str(folder).split("/") if n]:
        if name.startswith(".") or "\\" in name or "\x00" in name:
            raise FolderError("That is not a PrintForge folder.")
        path = path / name
        if path.is_symlink() or workspace.is_print(path):
            raise FolderError("That is not a PrintForge folder.")
    return path


def _existing(folder: str) -> Path:
    path = _resolve(folder)
    if not path.is_dir():
        raise FolderError(f"There is no folder named {folder!r}. It may have been moved.")
    return path


def _is_same(a: Path, b: Path) -> bool:
    return a.exists() and b.exists() and a.samefile(b)


def create_folder(name: str, parent: str = "") -> str:
    base = _existing(parent)
    if len(base.relative_to(workspace.home()).parts) >= workspace.MAX_DEPTH:
        raise FolderError(f"Folders can go {workspace.MAX_DEPTH} levels deep.")
    path = base / _clean_name(name)
    if path.exists():
        raise FolderError(f"There is already something named “{path.name}” here.")
    path.mkdir()
    return path.relative_to(workspace.home()).as_posix()


def rename_folder(folder: str, name: str) -> str:
    path = _existing(folder)
    if path == workspace.home():
        raise FolderError("The main folder can't be renamed here.")
    target = path.with_name(_clean_name(name))
    if target.exists() and not _is_same(path, target):  # the same one when only the case changes
        raise FolderError(f"There is already something named “{target.name}” here.")
    path.rename(target)
    return target.relative_to(workspace.home()).as_posix()


def remove_folder(folder: str) -> str:
    """Take a folder away and keep what's in it: everything moves up a level."""
    path = _existing(folder)
    if path == workspace.home():
        raise FolderError("The main folder can't be removed.")
    children = [c for c in path.iterdir() if c.name != ".DS_Store"]
    for child in children:
        target = path.parent / child.name
        if target.exists():
            raise FolderError(f"“{child.name}” can't move up, because that name is taken there. Move or rename it first.")
    for child in children:
        shutil.move(str(child), str(path.parent / child.name))
    (path / ".DS_Store").unlink(missing_ok=True)
    path.rmdir()
    return "" if path.parent == workspace.home() else path.parent.relative_to(workspace.home()).as_posix()


def move(slug: str, folder: str) -> None:
    source = _folder(slug)
    if source is None or "." in slug:  # a space's own copy stays in its space
        raise FolderError(f"There is no print named {slug!r}.")
    target = _existing(folder) / source.name
    if target == source:
        return
    if target.exists():
        raise FolderError(f"There is already something named “{target.name}” there.")
    shutil.move(str(source), str(target))


def ensure_folder(folder: str) -> str:
    """The folder with this path, made if it isn't there. "" is the top."""
    path = ""
    for name in [n for n in str(folder or "").split("/") if n.strip()]:
        wanted = f"{path}/{_clean_name(name)}".lstrip("/")
        path = wanted if _resolve(wanted).is_dir() else create_folder(name, path)
    return path
