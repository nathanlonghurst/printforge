"""`printforge --http`: serve the same MCP tools over Streamable HTTP, for apps
that connect from the cloud (ChatGPT, claude.ai custom connectors).

Those apps reach the server through a public https URL, so:
- the MCP endpoint lives at /mcp/<secret>; anyone without the full URL gets 404,
- `--tunnel` starts a Cloudflare quick tunnel (needs `cloudflared` installed)
  and prints the URL to paste into the app,
- exports are limited to the PrintForge folder (see server.REMOTE).

Unlike stdio mode, stdout is not the MCP channel here, so printing is fine.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from mcp.server.transport_security import TransportSecuritySettings

from . import server

TUNNEL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")

CLOUDFLARED_INSTALL = """\
--tunnel needs Cloudflare's free `cloudflared` program (no account needed):
  macOS:   brew install cloudflared
  Windows: winget install --id Cloudflare.cloudflared
  Linux:   https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/
Then run this command again."""


def new_secret() -> str:
    return secrets.token_urlsafe(24)


def mcp_path(secret: str) -> str:
    return f"/mcp/{secret}"


def build_app(secret: str):
    """The Starlette app: MCP at /mcp/<secret>, stateless JSON responses (works
    well through tunnels; PrintForge keeps no per-session state)."""
    server.REMOTE = True
    return server.mcp.streamable_http_app(
        streamable_http_path=mcp_path(secret),
        stateless_http=True,
        json_response=True,
        # The tunnel sends its own Host header; the unguessable path is what
        # keeps other sites and strangers out instead.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )


def _say(msg: str = "") -> None:
    print(msg, file=sys.stderr, flush=True)


def _banner(url: str, copied: bool = False) -> None:
    _say("")
    _say("=" * 72)
    _say("PrintForge is online. Paste this URL into your AI app:")
    _say("")
    _say(f"  {url}")
    _say("")
    if copied:
        _say("  (It's already copied - just paste it.)")
        _say("")
    _say("  ChatGPT: turn on developer mode, add a custom app/connector with this")
    _say("           URL and choose No authentication")
    _say("  Claude:  Settings > Connectors > Add custom connector")
    _say("")
    _say("Keep this window open while you use it. Anyone with the URL can use")
    _say("PrintForge on this computer, so don't share it. Ctrl+C to stop.")
    _say("=" * 72)
    _say("")


def _cloudflared() -> str | None:
    exe = shutil.which("cloudflared")
    if exe:
        return exe
    # winget installs here but a window opened earlier won't have it on PATH yet.
    for candidate in (
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "cloudflared" / "cloudflared.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "cloudflared" / "cloudflared.exe",
        Path("/opt/homebrew/bin/cloudflared"),
        Path("/usr/local/bin/cloudflared"),
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def _start_tunnel(exe: str, port: int) -> subprocess.Popen:
    return subprocess.Popen(
        [exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf8",
        errors="replace",
    )


def find_tunnel_url(lines) -> str | None:
    """Read cloudflared's log until it prints its trycloudflare.com address."""
    for line in lines:
        if m := TUNNEL_RE.search(line):
            return m.group(0)
    return None


def dns_ready(host: str) -> bool:
    """True once Cloudflare's DNS answers for the new tunnel host. Asked over
    DNS-over-HTTPS so a "not found" answer never lands in this computer's own
    DNS cache. Fresh quick-tunnel names can take several minutes to appear."""
    url = f"https://cloudflare-dns.com/dns-query?name={host}&type=A"
    req = urllib.request.Request(url, headers={"Accept": "application/dns-json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
    except Exception:
        return False
    return data.get("Status") == 0 and bool(data.get("Answer"))


def copy_to_clipboard(text: str) -> bool:
    for argv in (["pbcopy"], ["clip"], ["wl-copy"], ["xclip", "-selection", "clipboard"]):
        if shutil.which(argv[0]):
            try:
                subprocess.run(argv, input=text, text=True, check=True, timeout=5)
                return True
            except Exception:
                continue
    return False


def _drain(proc: subprocess.Popen) -> None:
    for _ in proc.stderr:  # keep reading so cloudflared never blocks on a full pipe
        pass


def supervise_tunnel(
    port: int,
    path: str,
    exe: str,
    *,
    start=_start_tunnel,
    ready=dns_ready,
    wait_seconds: float = 600,
    poll_seconds: float = 10,
    attempts: int = 3,
    procs: list | None = None,
) -> str | None:
    """Start a quick tunnel, wait until its address works, print it. Starts a
    fresh tunnel if Cloudflare never publishes the address. Returns the URL."""
    procs = procs if procs is not None else []
    for attempt in range(1, attempts + 1):
        proc = start(exe, port)
        procs.append(proc)
        base = find_tunnel_url(proc.stderr)
        if not base:
            _say("cloudflared stopped before it gave an address.")
            proc.terminate()
            continue
        host = base.removeprefix("https://")
        _say("Got a tunnel. Waiting for Cloudflare to switch it on - this usually takes")
        _say("a few seconds but can take several minutes...")
        threading.Thread(target=_drain, args=(proc,), daemon=True).start()
        waited = 0.0
        next_note = 60.0
        while not ready(host):
            if proc.poll() is not None or waited >= wait_seconds:
                break
            time.sleep(poll_seconds)
            waited += poll_seconds
            if waited >= next_note:
                _say(f"  still waiting ({int(waited // 60)} min)...")
                next_note += 60
        else:
            url = base + path
            copied = copy_to_clipboard(url)
            _banner(url, copied)
            return url
        _say("Cloudflare didn't switch that tunnel on. Trying a new one...")
        proc.terminate()
    _say("Could not get a working tunnel from Cloudflare. Try again in a few minutes.")
    return None


def run(host: str = "127.0.0.1", port: int = 8790, tunnel: bool = False) -> None:
    import uvicorn

    secret = new_secret()
    path = mcp_path(secret)
    app = build_app(secret)

    procs: list[subprocess.Popen] = []
    if tunnel:
        exe = _cloudflared()
        if not exe:
            _say(CLOUDFLARED_INSTALL)
            sys.exit(1)
        _say("Starting PrintForge for ChatGPT / claude.ai...")
        threading.Thread(
            target=supervise_tunnel, args=(port, path, exe), kwargs={"procs": procs}, daemon=True
        ).start()
    else:
        _say(f"PrintForge MCP over HTTP: http://{host}:{port}{path}")
        _say("This is only reachable from this computer. ChatGPT and claude.ai need a public")
        _say("https URL: run `printforge --http --tunnel` instead.")

    try:
        uvicorn.run(app, host=host, port=port, log_level="warning")
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.terminate()
