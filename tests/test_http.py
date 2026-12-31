"""`printforge --http`: the real Streamable HTTP server, driven by the MCP client."""

import io
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest
import uvicorn
from conftest import needs_openscad
from mcp import Client

from printforge import cli, http_server, server, workspace



def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def http_url():
    secret = http_server.new_secret()
    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(http_server.build_app(secret), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not srv.started and time.time() < deadline:
        time.sleep(0.05)
    assert srv.started, "HTTP server did not start"
    yield f"http://127.0.0.1:{port}", http_server.mcp_path(secret)
    srv.should_exit = True
    thread.join(timeout=10)
    server.REMOTE = False


async def test_tools_over_http(http_url):
    base, path = http_url
    async with Client(base + path) as client:
        tools = {t.name for t in (await client.list_tools()).tools}
        assert {"read_guide", "check_model", "open_viewer", "export_model"} <= tools
        guide = await client.call_tool("read_guide", {})
        assert "Customizer" in " ".join(getattr(b, "text", "") for b in guide.content)


def test_wrong_secret_is_404(http_url):
    base, _ = http_url
    for path in ("/mcp", "/mcp/not-the-secret", "/"):
        req = urllib.request.Request(base + path, data=b"{}", headers={"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req, timeout=5)
        assert exc.value.code == 404, path


@needs_openscad
async def test_remote_exports_stay_in_printforge_folder(http_url, tmp_path):
    base, path = http_url
    async with Client(base + path) as client:
        made = await client.call_tool("check_model", {"name": "cube", "code": "cube([20, 10, 5]);"})
        assert not made.is_error
        bad = await client.call_tool("export_model", {"name": "cube", "formats": ["scad"], "folder": str(tmp_path / "elsewhere")})
        assert bad.is_error
        assert not (tmp_path / "elsewhere").exists()

        inside = workspace.home() / "mine"
        ok = await client.call_tool("export_model", {"name": "cube", "formats": ["scad"], "folder": str(inside)})
        assert not ok.is_error
        assert (inside / "cube.scad").exists()


def test_tunnel_without_cloudflared_explains_install(monkeypatch, capsys):
    monkeypatch.setattr(http_server, "_cloudflared", lambda: None)
    with pytest.raises(SystemExit) as exc:
        cli.main(["--http", "--tunnel", "--port", str(_free_port())])
    assert exc.value.code == 1
    assert "brew install cloudflared" in capsys.readouterr().err
    server.REMOTE = False


LOG = (
    "2026-12-16T19:00:00Z INF Requesting new quick Tunnel on trycloudflare.com...\n"
    "2026-12-16T19:00:01Z INF |  https://brave-otter-{n}.trycloudflare.com  |\n"
    "2026-12-16T19:00:02Z INF Registered tunnel connection\n"
)


class FakeProc:
    def __init__(self, n):
        self.stderr = io.StringIO(LOG.format(n=n))
        self.terminated = False

    def poll(self):
        return 0 if self.terminated else None

    def terminate(self):
        self.terminated = True


def test_tunnel_url_waits_for_dns_then_is_shown(monkeypatch, capsys):
    monkeypatch.setattr(http_server, "copy_to_clipboard", lambda text: True)
    answers = iter([False, False, True])
    procs = []
    url = http_server.supervise_tunnel(
        1, "/mcp/abc", "cloudflared",
        start=lambda exe, port: FakeProc(1), ready=lambda host: next(answers),
        poll_seconds=0, procs=procs,
    )
    assert url == "https://brave-otter-1.trycloudflare.com/mcp/abc"
    err = capsys.readouterr().err
    assert url in err and "already copied" in err
    assert len(procs) == 1 and not procs[0].terminated


def test_tunnel_that_never_resolves_is_replaced(monkeypatch, capsys):
    monkeypatch.setattr(http_server, "copy_to_clipboard", lambda text: False)
    counter = iter(range(1, 10))
    procs = []
    url = http_server.supervise_tunnel(
        1, "/mcp/abc", "cloudflared",
        start=lambda exe, port: FakeProc(next(counter)),
        ready=lambda host: host.startswith("brave-otter-2"),
        wait_seconds=0, poll_seconds=0, procs=procs,
    )
    assert url == "https://brave-otter-2.trycloudflare.com/mcp/abc"
    assert procs[0].terminated and not procs[1].terminated
    assert "Trying a new one" in capsys.readouterr().err
