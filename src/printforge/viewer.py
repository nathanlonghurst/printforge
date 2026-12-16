"""Local HTTP viewer: a single-process stdlib server on 127.0.0.1 that shows a
model in 3D, rebuilds it through OpenSCAD when the user moves a slider, and
lets them send feedback back to the AI.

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
import threading
import urllib.parse
import webbrowser
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import check as check_mod
from . import openscad, params, workspace

logger = logging.getLogger("printforge.viewer")

WEB_DIR = Path(__file__).parent / "web"
MAX_CACHE = 24

_lock = threading.Lock()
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
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        return json.loads(raw.decode("utf8"))

    # ---- routing -------------------------------------------------------
    def do_GET(self):  # noqa: N802
        if not self._host_ok():
            return self._forbidden("Unexpected Host header.")
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path.startswith("/m/"):
            return self._serve_page(path[len("/m/"):])
        if path.startswith("/static/"):
            return self._serve_static(path[len("/static/"):])
        if path.startswith("/api/"):
            if not self._token_ok(query):
                return self._forbidden("Missing or invalid token.")
            return self._api_get(path, query)
        self.send_response(404)
        self.end_headers()

    def do_POST(self):  # noqa: N802
        if not self._host_ok():
            return self._forbidden("Unexpected Host header.")
        if not self._origin_ok():
            return self._forbidden("Unexpected Origin header.")
        if not self._token_ok():
            return self._forbidden("Missing or invalid token.")
        parsed = urllib.parse.urlsplit(self.path)
        return self._api_post(parsed.path)

    # ---- page / static ---------------------------------------------------
    def _serve_page(self, slug: str) -> None:
        index = WEB_DIR / "index.html"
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
        # parts: ["api", "m", "<slug>", ...]
        if len(parts) >= 3 and parts[0] == "api" and parts[1] == "m":
            slug = parts[2]
            rest = parts[3:]
            if not rest:
                return self._api_get_model(slug)
            if rest == ["version"]:
                return self._api_get_version(slug)
            if rest == ["download"]:
                fmt = (query.get("format") or ["scad"])[0]
                values_raw = (query.get("values") or ["{}"])[0]
                return self._api_download(slug, fmt, values_raw)
        self._send_json(404, {"ok": False, "error": "Unknown endpoint."})

    def _api_post(self, path: str) -> None:
        parts = [p for p in path.split("/") if p]
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "m":
            slug, action = parts[2], parts[3]
            try:
                body = self._read_json_body()
            except (ValueError, json.JSONDecodeError):
                return self._send_json(400, {"ok": False, "error": "Invalid JSON body."})
            if action == "render":
                return self._api_render(slug, body)
            if action == "feedback":
                return self._api_feedback(slug, body)
        self._send_json(404, {"ok": False, "error": "Unknown endpoint."})

    def _api_get_model(self, slug: str) -> None:
        source = workspace.load_source(slug)
        if source is None:
            return self._send_json(404, {"ok": False, "error": f"No saved model named {slug!r}."})
        meta = workspace.load_meta(slug)
        visible = [p.to_dict() for p in params.parse(source) if not p.hidden]
        values = {p.name: p.value for p in params.parse(source) if not p.hidden}
        self._send_json(200, {
            "name": meta.get("name", slug),
            "slug": slug,
            "version": meta.get("version"),
            "source": source,
            "parameters": visible,
            "values": values,
        })

    def _api_get_version(self, slug: str) -> None:
        meta = workspace.load_meta(slug)
        self._send_json(200, {"version": meta.get("version")})

    def _api_render(self, slug: str, body: dict) -> None:
        source = workspace.load_source(slug)
        if source is None:
            return self._send_json(404, {"ok": False, "error": f"No saved model named {slug!r}."})
        values = body.get("values") or {}
        key = _cache_key(source, values)
        cached = _cache_get(key)
        if cached is not None:
            return self._send_bytes(200, cached, "model/stl")
        try:
            with _build_lock:
                cached = _cache_get(key)  # re-check: another thread may have built it while we waited
                if cached is None:
                    report = check_mod.check(source, values)
                    if not report.ok:
                        return self._send_json(422, {"ok": False, "problems": report.problems, "hints": report.hints})
                    cached = report.stl
                    _cache_put(key, cached)
        except openscad.OpenSCADNotFound as exc:
            return self._send_json(500, {"ok": False, "error": str(exc)})
        self._send_bytes(200, cached, "model/stl")

    def _api_feedback(self, slug: str, body: dict) -> None:
        values = body.get("values") or {}
        note = body.get("note") or ""
        workspace.save_feedback(slug, values, note)
        self._send_json(200, {"ok": True})

    def _api_download(self, slug: str, fmt: str, values_raw: str) -> None:
        source = workspace.load_source(slug)
        if source is None:
            return self._send_json(404, {"ok": False, "error": f"No saved model named {slug!r}."})
        try:
            values = json.loads(values_raw) if values_raw else {}
        except json.JSONDecodeError:
            return self._send_json(400, {"ok": False, "error": "values must be JSON."})
        try:
            final_source = params.apply_values(source, values)
        except params.ParamError as exc:
            return self._send_json(422, {"ok": False, "problems": [str(exc)]})

        if fmt not in ("scad", "stl", "3mf"):
            return self._send_json(400, {"ok": False, "error": "format must be scad, stl or 3mf."})

        if fmt == "scad":
            data = final_source.encode("utf8")
            content_type = "text/plain; charset=utf-8"
        else:
            try:
                with _build_lock:
                    result = openscad.build(final_source, fmt)
            except openscad.OpenSCADNotFound as exc:
                return self._send_json(500, {"ok": False, "error": str(exc)})
            except openscad.BuildError as exc:
                return self._send_json(422, {"ok": False, "problems": [str(exc)]})
            data = result.data
            content_type = "model/stl" if fmt == "stl" else "model/3mf"

        self._send_bytes(200, data, content_type, headers={
            "Content-Disposition": f'attachment; filename="{slug}.{fmt}"',
        })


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
        server = ThreadingHTTPServer(("127.0.0.1", _pick_port()), Handler)
        thread = threading.Thread(target=server.serve_forever, name="printforge-viewer", daemon=True)
        thread.start()
        _server = server
        _thread = thread
        port = server.server_address[1]
        logger.info("PrintForge viewer listening on 127.0.0.1:%s", port)
        return f"http://127.0.0.1:{port}"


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
