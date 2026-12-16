"""Where models live on disk: one folder per model under PRINTFORGE_HOME
(default ~/PrintForge). The viewer and the MCP tools share these files, so a
note the user sends from the browser is waiting when the AI asks for it."""

import json
import os
import re
import time
from pathlib import Path

SLUG_RE = re.compile(r"[^a-z0-9]+")


def home() -> Path:
    root = Path(os.environ.get("PRINTFORGE_HOME") or Path.home() / "PrintForge").expanduser()
    root.mkdir(parents=True, exist_ok=True)
    return root


def slugify(name: str) -> str:
    slug = SLUG_RE.sub("-", (name or "").strip().lower()).strip("-")[:60].strip("-")
    return slug or "model"


def model_dir(slug: str) -> Path:
    slug = slugify(slug)
    path = home() / slug
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf8")
    tmp.replace(path)


def save_model(name: str, source: str) -> str:
    """Store the latest source (and keep every version). Returns the slug."""
    slug = slugify(name)
    folder = model_dir(slug)
    versions = folder / "versions"
    versions.mkdir(exist_ok=True)
    count = len(list(versions.glob("*.scad"))) + 1
    (versions / f"{count:03d}.scad").write_text(source, encoding="utf8")
    (folder / f"{slug}.scad").write_text(source, encoding="utf8")
    meta = load_meta(slug)
    meta.update({"name": name, "slug": slug, "version": count, "updated": time.time()})
    _write_json(folder / "meta.json", meta)
    return slug


def load_meta(slug: str) -> dict:
    path = model_dir(slug) / "meta.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf8"))
    return {}


def load_source(slug: str) -> str | None:
    path = model_dir(slug) / f"{slugify(slug)}.scad"
    return path.read_text(encoding="utf8") if path.exists() else None


def save_feedback(slug: str, values: dict, note: str) -> dict:
    meta = load_meta(slug)
    feedback = {
        "values": values,
        "note": note.strip()[:4000],
        "sent_at": time.time(),
        "model_version": meta.get("version"),
        "read": False,
    }
    _write_json(model_dir(slug) / "feedback.json", feedback)
    return feedback


def load_feedback(slug: str, mark_read: bool = True) -> dict | None:
    path = model_dir(slug) / "feedback.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf8"))
    if mark_read and not data.get("read"):
        _write_json(path, {**data, "read": True})
    return data


def list_models() -> list[dict]:
    out = []
    for meta_path in sorted(home().glob("*/meta.json")):
        try:
            out.append(json.loads(meta_path.read_text(encoding="utf8")))
        except (OSError, json.JSONDecodeError):
            continue
    return sorted(out, key=lambda m: m.get("updated", 0), reverse=True)
