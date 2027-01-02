"""Local HTTP viewer: a single-process stdlib server on 127.0.0.1 that shows a
model in 3D, rebuilds it through OpenSCAD when the user moves a slider, and
lets them copy a change request for the AI.

Contract the MCP server relies on:

    open_model(slug: str, open_browser: bool = True) -> str
        Start the viewer HTTP server if it isn't running (127.0.0.1, free
        port, daemon thread), optionally open the browser, and return the
        page URL.
    ensure_running() -> str
        Start the server if needed and return its base URL (no slug/token).
    stop()
        Shut the server down (tests only).

stdout is the MCP stdio channel - never print to it. Logging here goes to
stderr (or is silenced) only.
"""

from __future__ import annotations

import hashlib
import json
import logging
import mimetypes
import os
import secrets
import sys
import tempfile
import threading
import urllib.parse
import webbrowser
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import check as check_mod
from . import colormesh, library, openscad, params, space, stl, workspace

logger = logging.getLogger("printforge.viewer")

WEB_DIR = Path(__file__).parent / "web"
MAX_CACHE = 24
MAX_BODY = 8_000_000  # the largest thing the page sends is a small picture

_lock = threading.Lock()
class _Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):  # a closed tab is not an error
            super().handle_error(request, client_address)


_server: ThreadingHTTPServer | None = None
_thread: threading.Thread | None = None
_token: str = ""
_build_lock = threading.Lock()  # serialize OpenSCAD builds globally
_cache: "OrderedDict[str, bytes]" = OrderedDict()
_cache_lock = threading.Lock()

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".map": "application/json; charset=utf-8",
    ".wasm": "application/wasm",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".woff2": "font/woff2",
}


def _content_type(path: Path) -> str:
    return CONTENT_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(str(path))[0] or "application/octet-stream"


def _cache_key(source: str, values: dict | None) -> str:
    payload = json.dumps({"source": source, "values": values or {}}, sort_keys=True).encode("utf8")
    return hashlib.sha256(payload).hexdigest()


def _cache_get(key: str) -> bytes | None:
    with _cache_lock:
        data = _cache.get(key)
        if data is not None:
            _cache.move_to_end(key)
        return data


def _cache_put(key: str, data: bytes) -> None:
    with _cache_lock:
        _cache[key] = data
        _cache.move_to_end(key)
        while len(_cache) > MAX_CACHE:
            _cache.popitem(last=False)


def _safe_static_path(rel: str) -> Path | None:
    """Resolve a /static/<rel> request under web/, refusing traversal."""
    rel = urllib.parse.unquote(rel)
    candidate = (WEB_DIR / rel).resolve()
    try:
        candidate.relative_to(WEB_DIR.resolve())
    except ValueError:
        return None
    return candidate


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "PrintForgeViewer/1"

    def log_message(self, fmt, *args):  # noqa: N802 - stdlib signature
        logger.debug("%s - %s", self.address_string(), fmt % args)

    # ---- helpers -----------------------------------------------------
    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, status: int, data: bytes, content_type: str, headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _forbidden(self, message: str) -> None:
        self._send_json(403, {"ok": False, "error": message})

    def _host_ok(self) -> bool:
        host = self.headers.get("Host", "")
        port = self.server.server_address[1]
        return host in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        port = self.server.server_address[1]
        return origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")

    def _token_ok(self, query: dict | None = None) -> bool:
        supplied = self.headers.get("X-PrintForge-Token", "")
        if not supplied and query:
            supplied = (query.get("t") or [""])[0]
        return bool(_token) and secrets.compare_digest(supplied, _token)

    def _read_json_body(self) -> dict:
        raw = self._read_body()
        body = json.loads(raw.decode("utf8")) if raw else {}
        if not isinstance(body, dict):
            raise ValueError("expected a JSON object")
        return body

    def _read_body(self) -> bytes:
        """do_POST calls this before anything else. What is left unread would be taken
        for the start of the next request on the same connection, and break that one."""
        if self._body is not None:
            return self._body
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self.close_connection = True
            raise ValueError("request is too large")
        self._body = self.rfile.read(length) if length > 0 else b""
        return self._body

    # ---- routing -------------------------------------------------------
    def do_GET(self):  # noqa: N802
        if not self._host_ok():
            return self._forbidden("Unexpected Host header.")
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path == "/":
            return self._serve_page("index.html")
        if path.startswith("/m/"):
            return self._serve_page("index.html")
        if path.startswith("/static/"):
            return self._serve_static(path[len("/static/"):])
        if path.startswith("/api/"):
            if not self._token_ok(query):
                return self._forbidden("Missing or invalid token.")
            return self._api_get(path, query)
        self.send_response(404)
        self.end_headers()

    def end_headers(self):
        if self.close_connection:
            self.send_header("Connection", "close")
        super().end_headers()

    def do_POST(self):  # noqa: N802
        self._body = None
        path = urllib.parse.urlsplit(self.path).path
        if path == "/api/import":  # large: read to a file once it is allowed
            self.close_connection = True
        else:
            try:
                self._read_body()
            except ValueError:
                return self._send_json(413, {"ok": False, "error": "That is too much at once."})
        if not self._host_ok():
            return self._forbidden("Unexpected Host header.")
        if not self._origin_ok():
            return self._forbidden("Unexpected Origin header.")
        if not self._token_ok():
            return self._forbidden("Missing or invalid token.")
        return self._api_post(path)

    # ---- page / static ---------------------------------------------------
    def _serve_page(self, page: str) -> None:
        index = WEB_DIR / page
        data = index.read_bytes()
        self._send_bytes(200, data, _content_type(index))

    def _serve_static(self, rel: str) -> None:
        path = _safe_static_path(rel)
        if path is None or not path.is_file():
            self.send_response(404)
            self.end_headers()
            return
        self._send_bytes(200, path.read_bytes(), _content_type(path))

    # ---- JSON API ----------------------------------------------------
    def _api_get(self, path: str, query: dict) -> None:
        parts = [p for p in path.split("/") if p]
        if parts == ["api", "library"]:
            return self._send_json(200, {"items": library.entries(), "folders": library.folders(), "trashed": library.trashed(), "home": library.short_home()})
        # parts: ["api", "m", "<slug>", ...]
        if len(parts) >= 3 and parts[0] == "api" and parts[1] == "m":
            slug = parts[2]
            rest = parts[3:]
            if not rest:
                return self._api_get_model(slug)
            if rest == ["thumb"]:
                path_ = library.thumb_path(slug)
                if path_ is None:
                    return self._send_json(404, {"ok": False, "error": "No picture yet."})
                return self._send_bytes(200, path_.read_bytes(), "image/png")
            if rest == ["version"]:
                return self._api_get_version(slug)
            if rest == ["download"]:
                fmt = (query.get("format") or ["scad"])[0]
                values_raw = (query.get("values") or ["{}"])[0]
                colors_raw = (query.get("colors") or ["{}"])[0]
                return self._api_download(slug, fmt, values_raw, colors_raw, (query.get("item") or [""])[0])
        self._send_json(404, {"ok": False, "error": "Unknown endpoint."})

    def _api_post(self, path: str) -> None:
        parts = [p for p in path.split("/") if p]
        if parts == ["api", "import"]:
            return self._api_import()
        if len(parts) == 3 and parts[:2] == ["api", "space"]:
            return self._api_space(parts[2])
        if len(parts) == 3 and parts[:2] == ["api", "folders"]:
            return self._api_folders(parts[2])
        if len(parts) == 4 and parts[:2] == ["api", "trash"] and parts[3] == "restore":
            slug = library.restore(parts[2])
            if slug is None:
                return self._send_json(409, {"ok": False, "error": "It could not be put back. Another print may use that name now."})
            return self._send_json(200, {"ok": True, "slug": slug})
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "m":
            slug, action = parts[2], parts[3]
            if action == "thumb":
                return self._api_save_thumb(slug)
            if action == "trash":
                trash_id = library.trash(slug)
                if trash_id is None:
                    return self._send_json(404, {"ok": False, "error": f"No saved model named {slug!r}."})
                return self._send_json(200, {"ok": True, "trash_id": trash_id})
            try:
                body = self._read_json_body()
            except (ValueError, json.JSONDecodeError):
                return self._send_json(400, {"ok": False, "error": "Invalid JSON body."})
            if action == "render":
                return self._api_render(slug, body)
            if action == "save":
                return self._api_save(slug, body)
        self._send_json(404, {"ok": False, "error": "Unknown endpoint."})

    def _api_space(self, action: str) -> None:
        """Save or export several prints placed together (see space.py)."""
        try:
            body = self._read_json_body()
        except (ValueError, json.JSONDecodeError):
            return self._send_json(400, {"ok": False, "error": "Invalid JSON body."})
        name = " ".join(str(body.get("name") or "").split())[:60] or "Space"
        fmt = body.get("format")
        if action in ("new", "add", "rename"):
            return self._change_space(action, name, body)
        if action not in ("export", "save") or (action == "export" and fmt not in ("scad", "stl", "3mf")):
            return self._send_json(404, {"ok": False, "error": "Unknown endpoint."})
        try:
            with _build_lock:
                objects = space.clean(body.get("objects"), empty=action == "save")
                if action == "save":
                    slug = space.save(name, objects, workspace.slugify(body["replacing"]) if body.get("replacing") else "")
                    return self._send_space(slug)
                data, note = space.export(name, objects, fmt)
        except (space.SpaceError, openscad.BuildError) as exc:
            return self._send_json(422, {"ok": False, "error": str(exc)})
        except openscad.OpenSCADNotFound as exc:
            return self._send_json(500, {"ok": False, "error": str(exc)})
        except OSError as exc:
            return self._send_json(500, {"ok": False, "error": f"The computer refused: {exc.strerror or exc}"})
        self._send_bytes(200, data, "application/octet-stream", {"X-PrintForge-Note": note} if note else None)

    def _send_space(self, slug: str) -> None:
        meta = workspace.load_meta(slug)
        self._send_json(200, {"ok": True, "slug": slug, "name": meta["name"], "version": meta.get("version"), "objects": meta["space"],
                              "versions": [workspace.load_meta(o["slug"]).get("version") for o in meta["space"]]})

    def _change_space(self, action: str, name: str, body: dict) -> None:
        slug = str(body.get("space") or "")
        if action != "new" and "space" not in (workspace.load_meta(slug) if library.exists(slug) else {}):
            return self._not_found(slug)
        try:
            with _build_lock:
                if action == "new":
                    slug = space.save(space.free_name(name), space.clean(body.get("objects") or [], empty=True))
                    if body.get("folder"):
                        library.move(slug, str(body["folder"]))
                elif action == "rename":
                    slug = space.rename(slug, name)
                else:
                    which = str(body.get("slug") or "")
                    if not library.exists(which):
                        return self._not_found(which)
                    return self._send_json(200, {"ok": True, "slug": space.add_copy(slug, which)})
            self._send_space(slug)
        except (space.SpaceError, library.FolderError) as exc:
            self._send_json(422, {"ok": False, "error": str(exc)})
        except OSError as exc:
            self._send_json(500, {"ok": False, "error": f"The computer refused: {exc.strerror or exc}"})

    def _api_folders(self, action: str) -> None:
        try:
            body = self._read_json_body()
        except (ValueError, json.JSONDecodeError):
            return self._send_json(400, {"ok": False, "error": "Invalid JSON body."})
        folder, name = str(body.get("folder") or ""), str(body.get("name") or "")
        try:
            with _build_lock:  # never move a print while its files are being written
                if action == "create":
                    folder = library.create_folder(name, folder)
                elif action == "rename":
                    folder = library.rename_folder(folder, name)
                elif action == "remove":
                    folder = library.remove_folder(folder)
                elif action == "move":
                    library.move(str(body.get("slug") or ""), folder)
                else:
                    return self._send_json(404, {"ok": False, "error": "Unknown endpoint."})
        except library.FolderError as exc:
            return self._send_json(409, {"ok": False, "error": str(exc)})
        except OSError as exc:
            return self._send_json(500, {"ok": False, "error": f"The computer refused: {exc.strerror or exc}"})
        self._send_json(200, {"ok": True, "folder": folder})

    def _not_found(self, slug: str) -> None:
        self._send_json(404, {"ok": False, "error": f"No saved model named {slug!r}."})

    def _api_get_model(self, slug: str) -> None:
        if not library.exists(slug):
            return self._not_found(slug)
        meta = workspace.load_meta(slug)
        imported = meta.get("kind") == "imported"
        source = None if imported else workspace.load_source(slug)
        if source is None and not imported:
            return self._not_found(slug)
        visible = [] if imported else [p for p in params.parse(source) if not p.hidden]
        self._send_json(200, {
            "name": meta.get("name", slug),
            "slug": slug,
            "version": meta.get("version"),
            "kind": "imported" if imported else "model",
            "file": meta.get("file"),
            "source": source,
            "parameters": [p.to_dict() for p in visible],
            "values": {p.name: p.value for p in visible},
            "colors": meta.get("colors") or {},
            "space": space.own(slug) if "space" in meta else None,
            "folder": library.folder_of(workspace.locate(slug)),
        })

    def _api_get_version(self, slug: str) -> None:
        meta = workspace.load_meta(slug) if library.exists(slug) else {}
        self._send_json(200, {"version": meta.get("version")})

    def _api_import(self) -> None:
        """A file the user dropped on the library page."""
        from . import importer

        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        name = Path((query.get("name") or [""])[0].replace("\\", "/")).name
        left = int(self.headers.get("Content-Length") or 0)
        too_big = left > importer.MAX_FILE_BYTES
        if too_big or Path(name).suffix.lower().lstrip(".") not in importer.FORMATS:
            error = "That file is too big." if too_big else "PrintForge can bring in .3mf, .stl and .scad files."
            return self._send_json(400, {"ok": False, "error": error})
        with tempfile.TemporaryDirectory(prefix="printforge-") as tmp:
            path = Path(tmp) / f"upload{Path(name).suffix.lower()}"
            with path.open("wb") as handle:
                while left > 0 and (chunk := self.rfile.read(min(left, 1 << 20))):
                    handle.write(chunk)
                    left -= len(chunk)
            if left:
                return self._send_json(400, {"ok": False, "error": "The file did not arrive in full. Try again."})
            try:
                with _build_lock:
                    report, _ = importer.run(str(path), name=Path(name).stem, pictures=False)
            except importer.ImportFileError as exc:
                return self._send_json(422, {"ok": False, "error": str(exc)})
            except openscad.OpenSCADNotFound as exc:
                return self._send_json(500, {"ok": False, "error": str(exc)})
        library.update_meta(report["library_name"], original_name=name)
        try:
            library.move(report["library_name"], (query.get("folder") or [""])[0])
        except (library.FolderError, OSError):
            pass  # it is imported all the same, just not in that folder
        self._send_json(200, {"ok": True, "slug": report["library_name"]})

    def _api_save_thumb(self, slug: str) -> None:
        try:
            version = json.loads(self.headers.get("X-PrintForge-Version") or "1")
            png = self._read_body()
        except ValueError:
            return self._send_json(400, {"ok": False, "error": "Invalid picture."})
        self._send_json(200, {"ok": library.save_thumb(slug, png, version)})

    def _api_render(self, slug: str, body: dict) -> None:
        """The mesh in colormesh.pack() form. Colors are the file's own; the
        page swaps in the ones the user picked."""
        if not library.exists(slug):
            return self._not_found(slug)
        meta = workspace.load_meta(slug)
        if meta.get("kind") == "imported":
            return self._render_imported(slug, meta)
        source = workspace.load_source(slug)
        if source is None:
            return self._not_found(slug)
        values = body.get("values") or {}
        key = _cache_key(source, values)
        cached = _cache_get(key)
        if cached is not None:
            return self._send_bytes(200, cached, MESH_TYPE)
        try:
            with _build_lock:
                cached = _cache_get(key)  # re-check: another thread may have built it while we waited
                if cached is None and meta.get("space") and space.is_heavy(source):
                    cached = colormesh.pack(space.mesh_parts(meta["space"]))
                    _cache_put(key, cached)
                elif cached is None:
                    report = check_mod.check(source, values, review=False)
                    if not report.ok:
                        return self._send_json(422, {"ok": False, "problems": report.problems, "hints": report.hints})
                    cached = colormesh.pack(_report_parts(report))
                    _cache_put(key, cached)
                    if not values or values == _defaults(source):
                        library.update_meta(slug, size_mm=report.size_mm)
        except openscad.OpenSCADNotFound as exc:
            return self._send_json(500, {"ok": False, "error": str(exc)})
        except space.SpaceError as exc:
            return self._send_json(422, {"ok": False, "problems": [str(exc)]})
        self._send_bytes(200, cached, MESH_TYPE)

    def _render_imported(self, slug: str, meta: dict) -> None:
        from . import importer

        key = _cache_key(f"imported:{slug}:{meta.get('version')}:{meta.get('updated')}", None)
        cached = _cache_get(key)
        if cached is None:
            try:
                cached = colormesh.pack(importer.load_parts(slug))
            except Exception as exc:  # a damaged file must show a message, not a dead page
                logger.debug("could not read imported model", exc_info=True)
                return self._send_json(422, {"ok": False, "problems": [f"This file could not be shown: {exc}"]})
            _cache_put(key, cached)
        self._send_bytes(200, cached, MESH_TYPE)

    def _api_save(self, slug: str, body: dict) -> None:
        """Keep the slider values and colors the user picked, as a new version."""
        if not library.exists(slug):
            return self._not_found(slug)
        meta = workspace.load_meta(slug)
        colors = _clean_colors(body.get("colors"))
        if meta.get("kind") == "imported":
            library.update_meta(slug, colors=colors, thumb_version=None)
            return self._send_json(200, {"ok": True, "version": meta.get("version")})
        source = workspace.load_source(slug)
        if source is None:
            return self._not_found(slug)
        try:
            final = params.apply_values(source, body.get("values") or {})
        except params.ParamError as exc:
            return self._send_json(422, {"ok": False, "problems": [str(exc)]})
        if final != source:
            try:
                with _build_lock:
                    report = check_mod.check(final, review=False)
            except openscad.OpenSCADNotFound as exc:
                return self._send_json(500, {"ok": False, "error": str(exc)})
            if not report.ok:
                return self._send_json(422, {"ok": False, "problems": report.problems})
            workspace.save_model(meta.get("name", slug), final, slug=slug)
        library.update_meta(slug, colors=colors, thumb_version=None)
        try:
            with _build_lock:
                library.save_print_files(slug)
        except (openscad.OpenSCADNotFound, openscad.BuildError, OSError) as exc:
            return self._send_json(500, {"ok": False, "error": f"Saved, but the print files could not be written: {exc}"})
        self._send_json(200, {"ok": True, "version": workspace.load_meta(slug).get("version")})

    def _api_download(self, slug: str, fmt: str, values_raw: str, colors_raw: str = "{}", item: str = "") -> None:
        if not library.exists(slug):
            return self._not_found(slug)
        meta = workspace.load_meta(slug)
        name = meta.get("name", slug)
        try:
            values = json.loads(values_raw) if values_raw else {}
            colors = _clean_colors(json.loads(colors_raw) if colors_raw else {})
        except json.JSONDecodeError:
            return self._send_json(400, {"ok": False, "error": "values and colors must be JSON."})
        if fmt == "original" and meta.get("kind") == "imported":
            path = workspace.model_dir(slug) / Path(meta.get("file") or "").name
            if not path.is_file():
                return self._send_json(404, {"ok": False, "error": "The original file is missing."})
            return self._send_file(path.read_bytes(), "application/octet-stream", path.name)
        if fmt not in ("scad", "stl", "3mf"):
            return self._send_json(400, {"ok": False, "error": "format must be scad, stl or 3mf."})
        if meta.get("kind") == "imported":
            return self._download_imported(slug, name, fmt, colors, item)
        source = workspace.load_source(slug)
        if source is None:
            return self._not_found(slug)
        try:
            final_source = params.apply_values(source, values)
        except params.ParamError as exc:
            return self._send_json(422, {"ok": False, "problems": [str(exc)]})

        if fmt == "scad":
            return self._send_file(final_source.encode("utf8"), "text/plain; charset=utf-8", f"{slug}.scad")
        try:
            with _build_lock:
                if fmt == "3mf":
                    data = colormesh.print_3mf(final_source, name, colors)
                else:
                    data = openscad.build(final_source, "stl").data
        except openscad.OpenSCADNotFound as exc:
            return self._send_json(500, {"ok": False, "error": str(exc)})
        except openscad.BuildError as exc:
            return self._send_json(422, {"ok": False, "problems": [str(exc)]})
        self._send_file(data, f"model/{fmt}", f"{slug}.{fmt}")

    def _download_imported(self, slug: str, name: str, fmt: str, colors: dict, item: str) -> None:
        from . import importer

        if fmt == "scad":
            return self._send_json(400, {"ok": False, "error": "This file was brought in, so it has no .scad code to save."})
        try:
            parts = [p for p in importer.load_parts(slug) if not item or p.item == item]
        except Exception as exc:
            logger.debug("could not read imported model", exc_info=True)
            return self._send_json(422, {"ok": False, "problems": [f"This file could not be read: {exc}"]})
        if not parts:
            return self._send_json(404, {"ok": False, "error": f"There is no object named {item!r} in this file."})
        if item:
            name = f"{name} {item}"
            slug = workspace.slugify(f"{slug}-{item}")
        data = colormesh.write(colormesh.recolor(parts, colors), name) if fmt == "3mf" else colormesh.to_stl(parts)
        self._send_file(data, f"model/{fmt}", f"{slug}.{fmt}")

    def _send_file(self, data: bytes, content_type: str, filename: str) -> None:
        safe = "".join(c if c.isascii() and (c.isalnum() or c in " ._-()") else "_" for c in filename)
        self._send_bytes(200, data, content_type, headers={"Content-Disposition": f'attachment; filename="{safe}"'})


MESH_TYPE = "application/x-printforge-mesh"


def _defaults(source: str) -> dict:
    return {p.name: p.value for p in params.parse(source) if not p.hidden}


def _clean_colors(colors) -> dict[str, str]:
    """{"#8E1B22": "#0044CC"}, keeping only real colors ("" = uncolored faces)."""
    if not isinstance(colors, dict):
        return {}
    out = {}
    for old, new in colors.items():
        old_hex, new_hex = colormesh.normal_hex(str(old)), colormesh.normal_hex(str(new))
        if new_hex and (old == "" or old_hex) and old_hex != new_hex:
            out[old_hex or ""] = new_hex
    return out


def _report_parts(report) -> list:
    if report.mesh_3mf:
        try:
            if parts := colormesh.read(report.mesh_3mf):
                return parts
        except Exception:  # an odd 3MF only costs the colors
            logger.debug("could not read colors", exc_info=True)
    return [colormesh.Part("Model", None, list(stl._triangles(report.stl or b"")))]


def _pick_port() -> int:
    env = os.environ.get("PRINTFORGE_VIEWER_PORT")
    if env:
        return int(env)
    return 0


def ensure_running() -> str:
    """Start the viewer server if it isn't running yet. Returns the base URL
    (no slug or token)."""
    global _server, _thread, _token
    with _lock:
        if _server is not None:
            port = _server.server_address[1]
            return f"http://127.0.0.1:{port}"
        _token = secrets.token_urlsafe(24)
        server = _Server(("127.0.0.1", _pick_port()), Handler)
        thread = threading.Thread(target=server.serve_forever, name="printforge-viewer", daemon=True)
        thread.start()
        _server = server
        _thread = thread
        port = server.server_address[1]
        logger.info("PrintForge viewer listening on 127.0.0.1:%s", port)
        return f"http://127.0.0.1:{port}"


def open_library(open_browser: bool = True) -> str:
    """Like open_model, for the page that lists every saved print."""
    url = f"{ensure_running()}/?t={_token}"
    if open_browser and not os.environ.get("PRINTFORGE_NO_BROWSER"):
        try:
            webbrowser.open(url)
        except Exception:
            logger.debug("webbrowser.open failed", exc_info=True)
    return url


def open_model(slug: str, open_browser: bool = True) -> str:
    """Start the viewer HTTP server if it isn't running, optionally open the
    browser, and return the page URL for this model."""
    base = ensure_running()
    url = f"{base}/m/{slug}?t={_token}"
    if open_browser and not os.environ.get("PRINTFORGE_NO_BROWSER"):
        try:
            webbrowser.open(url)
        except Exception:
            logger.debug("webbrowser.open failed", exc_info=True)
    return url


def wait() -> None:
    """Block while the server runs (the `printforge library` command)."""
    while (thread := _thread) is not None and thread.is_alive():
        thread.join(1)


def stop() -> None:
    """Shut the viewer server down. Tests only - the MCP server runs for the
    lifetime of the process."""
    global _server, _thread, _token
    with _lock:
        if _server is not None:
            _server.shutdown()
            _server.server_close()
        _server = None
        _thread = None
        _token = ""
        with _cache_lock:
            _cache.clear()
