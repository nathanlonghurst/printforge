"""Real self-update test, on any OS: build a copy that claims to be 0.0.1, start it
the way an AI app does (uvx + stdio), and check that the newest PyPI version answers.
Then again with PyPI unreachable: the old copy must answer. Finally the same
hand-off in --http mode, which is how the ChatGPT launcher starts it.

    uv run python scripts/e2e_self_update.py
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OLD = "0.0.1"


def build_old(tmp: Path) -> Path:
    src = tmp / "src"
    shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns(".git", ".venv", "dist", "__pycache__", "docs", "tests"))
    for rel, pattern, new in [
        ("pyproject.toml", r'(?m)^version = ".*"', f'version = "{OLD}"'),
        ("src/printforge/__init__.py", r'__version__ = ".*"', f'__version__ = "{OLD}"'),
    ]:
        path = src / rel
        text, n = re.subn(pattern, new, path.read_text(encoding="utf8"), count=1)
        assert n == 1, rel
        path.write_text(text, encoding="utf8")
    subprocess.run(["uv", "build", "-q", "--wheel", "-o", str(tmp / "dist")], cwd=src, check=True)
    return next((tmp / "dist").glob("*.whl"))


def talk(wheel: Path, extra_env: dict, timeout: float = 120) -> tuple[str, list[str], int, str]:
    """Initialize, list tools, close stdin. -> (version, tool names, exit code, stderr)"""
    env = {**os.environ, **extra_env}
    for name in ("PRINTFORGE_NO_UPDATE", "PRINTFORGE_UPDATED"):
        env.pop(name, None)
    proc = subprocess.Popen(["uvx", "--from", str(wheel), "printforge"], env=env, text=True, encoding="utf8",
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    err: list[str] = []
    reader = threading.Thread(target=lambda: err.extend(proc.stderr), daemon=True)
    reader.start()
    killer = threading.Timer(timeout, proc.kill)
    killer.start()

    def send(msg):
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", **msg}) + "\n")
        proc.stdin.flush()

    def answer(wanted):
        for line in proc.stdout:
            msg = json.loads(line)  # anything that isn't JSON would break the AI app too
            if msg.get("id") == wanted:
                return msg["result"]
        raise AssertionError(f"server closed without answering {wanted}:\n{''.join(err)}")

    try:
        send({"id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "e2e", "version": "1"}}})
        version = answer(1)["serverInfo"]["version"]
        send({"method": "notifications/initialized"})
        send({"id": 2, "method": "tools/list"})
        tools = [t["name"] for t in answer(2)["tools"]]
        proc.stdin.close()  # what the app does when it quits
        code = proc.wait(timeout=20)
    finally:
        killer.cancel()
        if proc.poll() is None:
            proc.kill()
    reader.join(5)
    return version, tools, code, "".join(err)


def talk_http(wheel: Path, port: int = 8797) -> tuple[str, str]:
    """Start in --http mode like the ChatGPT launcher. -> (version, output)"""
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}
    proc = subprocess.Popen(["uvx", "--from", str(wheel), "printforge", "--http", "--port", str(port)], env=env,
                            text=True, encoding="utf8", errors="replace", stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out: list[str] = []
    threading.Thread(target=lambda: out.extend(proc.stdout), daemon=True).start()
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "e2e", "version": "1"}}}).encode()
    try:
        end = time.monotonic() + 90
        while time.monotonic() < end:
            if m := re.search(rf"http://127\.0\.0\.1:{port}/mcp/[\w-]+", "".join(out)):
                req = urllib.request.Request(m.group(0), body, {
                    "Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
                try:
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        return json.load(resp)["result"]["serverInfo"]["version"], "".join(out)
                except urllib.error.URLError:
                    pass  # link printed, server still starting
            time.sleep(0.5)
        raise AssertionError("--http never answered:\n" + "".join(out))
    finally:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        else:
            proc.terminate()


def main() -> None:
    with urllib.request.urlopen("https://pypi.org/pypi/printforge/json", timeout=15) as resp:
        newest = json.load(resp)["info"]["version"]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        wheel = build_old(Path(tmp))
        dead = "http://127.0.0.1:9"
        # Online first: it also downloads the dependencies the offline run needs.
        for label, env, expected in [
            ("online", {}, newest),
            ("offline", {"HTTPS_PROXY": dead, "HTTP_PROXY": dead, "ALL_PROXY": dead, "UV_OFFLINE": "1"}, OLD),
        ]:
            started = time.monotonic()
            version, tools, code, err = talk(wheel, env)
            print(f"{label}: {version} answered, {len(tools)} tools, exit {code}, {time.monotonic() - started:.1f}s")
            print("  " + err.strip().replace("\n", "\n  "))
            assert version == expected, f"{label}: expected {expected}, got {version}"
            assert "check_model" in tools and code == 0
        version, out = talk_http(wheel)
        print(f"--http (ChatGPT launcher): {version} answered")
        assert version == newest, out
    print("self-update OK")


if __name__ == "__main__":
    sys.exit(main())
