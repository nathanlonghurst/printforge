"""Drive PrintForge in a real browser with the Playwright CLI. Shared by the
e2e_*.py scripts, which can run at the same time: each has its own browser
session, folder and port."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CLI = "@playwright/cli@0.1.27"
SIZE = "(document.getElementById('model-size')?.textContent || '')"


class Browser:
    def __init__(self, session: str):
        self.session = session
        self.tmp = Path(tempfile.mkdtemp(prefix=f"{session}-"))
        os.environ["PRINTFORGE_HOME"] = str(self.tmp / "home")
        self.npx = shutil.which("npx")
        assert self.npx, "Node (npx) is not installed"

    def __enter__(self):
        return self

    def __exit__(self, failed, *_):
        if failed:
            self._screenshot(self._run)
        self._run("close", timeout=30)

    def _run(self, *args: str, timeout: float = 60):
        return subprocess.run([self.npx, "-y", CLI, f"-s={self.session}", *args], cwd=self.tmp, capture_output=True,
                              text=True, encoding="utf8", timeout=timeout)

    def open(self, url: str) -> None:
        self("open", url, *[a for a in sys.argv[1:] if a.startswith("--browser")])
        self("resize", "1280", "800")

    def __call__(self, *args: str) -> str:
        started = time.monotonic()
        proc = self._run(*args)
        out = proc.stdout + proc.stderr
        if (took := time.monotonic() - started) > 8:
            print(f"  slow: {args[0]} took {took:.1f}s", flush=True)
        assert proc.returncode == 0 and "### Error" not in out, f"{args}:\n{out}"
        return out

    def js(self, expr: str):
        out = self("eval", f"() => JSON.stringify({expr})")
        return json.loads(json.loads(out.split("### Result\n", 1)[1].split("\n###", 1)[0]))

    def wait_for(self, expr: str, what: str, seconds: float = 30):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if value := self.js(expr):
                return value
            time.sleep(0.3)
        raise AssertionError(f"timed out waiting for {what}. Page says: {self.js('document.body.innerText')[:600]}")

    def choose(self, trigger: str, option: str) -> None:
        """Pick from one of the page's own drop-down lists."""
        self("click", trigger)
        self("click", f'role=option[name="{option}"]')

    def export(self, fmt: str) -> Path:
        """Use the Export menu, and return the downloaded file."""
        for old in self.tmp.glob(f".playwright-cli/*.{fmt}"):
            old.unlink()
        self("click", "#export-btn")
        self("click", f"#dl-{fmt}")
        end = time.monotonic() + 40
        while time.monotonic() < end:
            if found := [p for p in self.tmp.glob(f".playwright-cli/*.{fmt}") if p.stat().st_size]:
                return found[0]
            self("snapshot")
            time.sleep(0.3)
        raise AssertionError(f"no .{fmt} was downloaded")

    def no_errors(self) -> None:
        try:
            errors = self("console", "error")
        except subprocess.TimeoutExpired:
            # Is it the page or the CLI? A frozen page can't answer this either.
            print("console command hung; page still answers:", self.js("document.title"), flush=True)
            errors = self("console", "error")
        assert "Errors: 0" in errors, errors
        print("no console errors")
        self._screenshot(self)

    def _screenshot(self, run) -> None:
        if shot := os.environ.get("SCREENSHOT"):
            run("screenshot", f"--filename={Path(shot).resolve()}")
