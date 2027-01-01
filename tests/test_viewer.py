"""Tests for the local viewer HTTP server."""

import json
import urllib.error
import urllib.request

import pytest

from printforge import openscad, viewer, workspace

MODEL_SOURCE = """\
// title: Test cube
/* [Size] */
// Width (mm)
width = 20; // [5:60]
// Height (mm)
height = 10; // [5:40]

/* [Hidden] */
$fn = 16;

cube([width, width, height]);
"""


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("PRINTFORGE_HOME", str(tmp_path))
    monkeypatch.setenv("PRINTFORGE_NO_BROWSER", "1")
    monkeypatch.delenv("PRINTFORGE_VIEWER_PORT", raising=False)
    yield
    viewer.stop()


def _has_openscad() -> bool:
    try:
        openscad.find_openscad()
        return True
    except openscad.OpenSCADNotFound:
        return False


def _get(url: str, token: str | None = None, host: str | None = None):
    headers = {}
    if token is not None:
        headers["X-PrintForge-Token"] = token
    req = urllib.request.Request(url, headers=headers)
    if host:
        req.host = host
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.getcode(), resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)


def _post(url: str, body: dict, token: str | None = None):
    data = json.dumps(body).encode("utf8")
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["X-PrintForge-Token"] = token
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.getcode(), resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)


def test_open_model_returns_url_with_token():
    slug = workspace.save_model("Test cube", MODEL_SOURCE)
    url = viewer.open_model(slug, open_browser=False)
    assert url.startswith("http://127.0.0.1:")
    assert f"/m/{slug}?t=" in url


def test_get_model_json():
    slug = workspace.save_model("Test cube", MODEL_SOURCE)
    base = viewer.ensure_running()
    token = viewer._token
    status, body, _ = _get(f"{base}/api/m/{slug}", token=token)
    assert status == 200
    data = json.loads(body)
    assert data["slug"] == slug
    assert data["name"] == "Test cube"
    assert data["values"]["width"] == 20
    names = [p["name"] for p in data["parameters"]]
    assert "width" in names and "height" in names


def test_get_model_json_404_for_unknown_slug():
    base = viewer.ensure_running()
    token = viewer._token
    status, _, _ = _get(f"{base}/api/m/does-not-exist", token=token)
    assert status == 404


@pytest.mark.skipif(not _has_openscad(), reason="OpenSCAD not installed")
def test_render_ok_returns_mesh():
    slug = workspace.save_model("Test cube", MODEL_SOURCE)
    base = viewer.ensure_running()
    token = viewer._token
    status, body, headers = _post(f"{base}/api/m/{slug}/render", {"values": {"width": 30}}, token=token)
    assert status == 200
    size = int.from_bytes(body[:4], "little")
    assert json.loads(body[4 : 4 + size])["parts"][0]["triangles"] == 12
    assert headers.get("Content-Type") == viewer.MESH_TYPE


@pytest.mark.skipif(not _has_openscad(), reason="OpenSCAD not installed")
def test_render_out_of_range_is_422():
    slug = workspace.save_model("Test cube", MODEL_SOURCE)
    base = viewer.ensure_running()
    token = viewer._token
    status, body, _ = _post(f"{base}/api/m/{slug}/render", {"values": {"width": 999}}, token=token)
    assert status == 422
    data = json.loads(body)
    assert data["ok"] is False
    assert data["problems"]


def test_wrong_token_is_403():
    slug = workspace.save_model("Test cube", MODEL_SOURCE)
    base = viewer.ensure_running()
    status, _, _ = _get(f"{base}/api/m/{slug}", token="not-the-real-token")
    assert status == 403


def test_missing_token_is_403():
    slug = workspace.save_model("Test cube", MODEL_SOURCE)
    base = viewer.ensure_running()
    status, _, _ = _get(f"{base}/api/m/{slug}")
    assert status == 403


def test_bad_host_header_is_403():
    slug = workspace.save_model("Test cube", MODEL_SOURCE)
    base = viewer.ensure_running()
    token = viewer._token
    port = base.rsplit(":", 1)[1]
    req = urllib.request.Request(f"{base}/api/m/{slug}", headers={"X-PrintForge-Token": token})
    req.add_header("Host", "evil.example.com")
    # urllib always sends the real Host header derived from the URL, so hit
    # the handler directly to exercise the DNS-rebinding guard.
    import http.client

    conn = http.client.HTTPConnection("127.0.0.1", int(port))
    conn.putrequest("GET", f"/api/m/{slug}", skip_host=True)
    conn.putheader("Host", "evil.example.com:12345")
    conn.putheader("X-PrintForge-Token", token)
    conn.endheaders()
    resp = conn.getresponse()
    assert resp.status == 403
    conn.close()


def test_static_path_traversal_is_blocked():
    workspace.save_model("Test cube", MODEL_SOURCE)
    base = viewer.ensure_running()
    status, _, _ = _get(f"{base}/static/../../../../etc/passwd")
    assert status in (403, 404)


@pytest.mark.skipif(not _has_openscad(), reason="OpenSCAD not installed")
def test_download_scad_contains_applied_value():
    slug = workspace.save_model("Test cube", MODEL_SOURCE)
    base = viewer.ensure_running()
    token = viewer._token
    values = json.dumps({"width": 42})
    import urllib.parse

    url = f"{base}/api/m/{slug}/download?format=scad&values={urllib.parse.quote(values)}&t={token}"
    status, body, headers = _get(url)
    assert status == 200
    text = body.decode("utf8")
    assert "width = 42;" in text
    assert "Content-Disposition" in headers
    assert "attachment" in headers["Content-Disposition"]


@pytest.mark.skipif(not _has_openscad(), reason="OpenSCAD not installed")
def test_save_keeps_values_and_colors_as_a_new_version():
    slug = workspace.save_model("Test cube", MODEL_SOURCE)
    base = viewer.ensure_running()
    token = viewer._token
    status, body, _ = _post(f"{base}/api/m/{slug}/save", {"values": {"width": 30}, "colors": {"": "#c12e1f", "x": "#000000"}}, token=token)
    assert status == 200 and json.loads(body)["version"] == 2
    data = json.loads(_get(f"{base}/api/m/{slug}", token=token)[1])
    assert data["values"]["width"] == 30 and data["colors"] == {"": "#C12E1F"}
    exports = workspace.model_dir(slug) / "exports"
    assert sorted(p.name for p in exports.iterdir()) == [f"{slug}.{f}" for f in ("3mf", "scad", "stl")]
    assert "width = 30;" in (exports / f"{slug}.scad").read_text()
    status, _, _ = _post(f"{base}/api/m/{slug}/save", {"values": {"width": 9999}}, token=token)
    assert status == 422 and workspace.load_meta(slug)["version"] == 2


def test_an_unread_body_does_not_break_the_next_request():
    """The page sends {} with every click. Left unread, it was taken for the start of the next request."""
    import http.client

    workspace.save_model("Test cube", MODEL_SOURCE)
    port = viewer.ensure_running().rsplit(":", 1)[1]
    conn = http.client.HTTPConnection("127.0.0.1", int(port))
    headers = {"X-PrintForge-Token": viewer._token, "Content-Type": "application/json"}

    def send(method, path, body=None, **extra):
        conn.request(method, path, body, {**headers, **extra})
        answer = conn.getresponse()
        return answer.status, answer.read()

    status, data = send("POST", "/api/m/test-cube/trash", "{}")
    assert status == 200
    assert send("POST", f"/api/trash/{json.loads(data)['trash_id']}/restore", "{}")[0] == 200
    assert send("GET", "/api/library")[0] == 200
    for path in ("/api/nothing", "/api/m/ghost/trash"):  # errors too
        assert send("POST", path, "{}")[0] == 404 and send("GET", "/api/library")[0] == 200
    assert send("POST", "/api/m/test-cube/trash", "{}", **{"X-PrintForge-Token": "wrong"})[0] == 403
    assert send("GET", "/api/library")[0] == 200
    conn.close()
