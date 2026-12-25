"""Keep `uvx printforge` installs current.

`uvx printforge` keeps reusing the first version it downloaded, so people would
never get fixes. When the server starts, this asks PyPI for the newest version
(a few seconds at most) and, if it is newer, hands over to
`uv tool run printforge==<newest>` with the same arguments. Offline, slow, or
anything unexpected: carry on with the version already running. Nothing is
printed to stdout, which belongs to the MCP connection.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

from . import __version__

PYPI_URL = "https://pypi.org/pypi/printforge/json"
CHECK_TIMEOUT = 3.0  # seconds for the PyPI question
FETCH_TIMEOUT = 120.0  # seconds to download the new version before giving up on it
HANDED_OFF = "PRINTFORGE_UPDATED"  # set in the new process so it never loops
OPT_OUT = "PRINTFORGE_NO_UPDATE"


def _log(msg: str) -> None:
    print(f"printforge: {msg}", file=sys.stderr, flush=True)


def parse_version(text: str) -> tuple[int, ...] | None:
    """'0.2.10' -> (0, 2, 10). Pre-releases and anything odd -> None (never auto-installed)."""
    if not re.fullmatch(r"\d+(\.\d+)*", text or ""):
        return None
    return tuple(int(p) for p in text.split("."))


def is_newer(candidate: str, current: str) -> bool:
    a, b = parse_version(candidate), parse_version(current)
    return a is not None and b is not None and a > b


def latest_on_pypi(timeout: float = CHECK_TIMEOUT) -> str | None:
    try:
        req = urllib.request.Request(PYPI_URL, headers={"User-Agent": f"printforge/{__version__}"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.load(resp)["info"]["version"]
    except Exception:  # offline, DNS, proxy, bad JSON: just keep the current version
        return None


def should_check(env: dict | None = None, module_file: str | None = None) -> bool:
    """Only for installs made by uvx: never for a local checkout (`uv run`), when
    opted out, or in a process that is itself the result of an update."""
    env = os.environ if env is None else env
    if env.get(OPT_OUT) or env.get(HANDED_OFF) or not env.get("UV"):
        return False
    return "site-packages" in Path(module_file or __file__).resolve().parts


def maybe_hand_off(argv: list[str], *, env: dict | None = None, module_file: str | None = None,
                   latest=latest_on_pypi, run=subprocess.run, execv=os.execve,
                   windows: bool = os.name == "nt") -> None:
    """Return to carry on with this version; otherwise this never returns."""
    env = dict(os.environ if env is None else env)
    if not should_check(env, module_file):
        return
    newest = latest()
    if not newest or not is_newer(newest, __version__):
        return
    uv = env["UV"]
    spec = f"printforge=={newest}"
    # Download it first; if that fails (flaky network), keep the version we have.
    # --refresh-package: uv caches PyPI's version list for a few minutes, so just
    # after a release it may not know the version PyPI's JSON already reports.
    try:
        fetch = [uv, "tool", "run", "--refresh-package", "printforge", spec, "--version"]
        ok = run(fetch, capture_output=True, timeout=FETCH_TIMEOUT).returncode == 0
    except Exception:
        ok = False
    if not ok:
        _log(f"PrintForge {newest} is available but couldn't be downloaded; using {__version__}.")
        return
    _log(f"updating {__version__} -> {newest}")
    env[HANDED_OFF] = "1"
    cmd = [uv, "tool", "run", spec, *argv]
    if windows:
        # Windows has no real exec: run it with our stdin/stdout and pass its exit code on.
        sys.exit(run(cmd, env=env).returncode)
    execv(uv, cmd, env)
