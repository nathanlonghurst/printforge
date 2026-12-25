"""Use the 3D viewer like a person, in a real browser, with the Playwright CLI.
Needs Node and OpenSCAD.

    uv run python scripts/e2e_viewer.py [--browser=chrome]
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CLI = "@playwright/cli@0.1.27"


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="printforge-e2e-"))
    os.environ["PRINTFORGE_HOME"] = str(tmp / "home")
    from printforge import server, viewer, workspace

    npx = shutil.which("npx")
    assert npx, "Node (npx) is not installed"

    def pw(*args: str) -> str:
        started = time.monotonic()
        proc = subprocess.run([npx, "-y", CLI, "-s=pf-e2e", *args], cwd=tmp, capture_output=True,
                              text=True, encoding="utf8", timeout=60)
        out = proc.stdout + proc.stderr
        if (took := time.monotonic() - started) > 8:
            print(f"  slow: {args[0]} took {took:.1f}s", flush=True)
        assert proc.returncode == 0 and "### Error" not in out, f"{args}:\n{out}"
        return out

    def js(expr: str):
        out = pw("eval", f"() => JSON.stringify({expr})")
        return json.loads(json.loads(out.split("### Result\n", 1)[1].split("\n###", 1)[0]))

    def wait_for(expr: str, what: str, seconds: float = 40):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if value := js(expr):
                return value
            time.sleep(0.5)
        raise AssertionError(f"timed out waiting for {what}")

    source = server._templates()["storage_box"]["source"]
    slug = workspace.save_model("Demo box", source)
    url = viewer.open_model(slug, open_browser=False)
    size = "(document.body.innerText.match(/[\\d.]+ × [\\d.]+ × [\\d.]+ mm/)||[''])[0]"
    try:
        pw("open", url, *[a for a in sys.argv[1:] if a.startswith("--browser")])
        first = wait_for(size, "the model to appear")
        print("model shown:", first)

        # Drawing: quiet when idle, busy while dragging, quiet again, and a
        # light/dark switch redraws.
        js("(()=>{window.draws=0;const p=WebGL2RenderingContext.prototype;for(const k of ['drawArrays','drawElements'])"
           "{const f=p[k];p[k]=function(...a){window.draws++;return f.apply(this,a)}}return 1})()")

        def draws_during(action) -> int:
            before = js("window.draws")
            action()
            return js("window.draws") - before

        def drag():
            pw("mousemove", "300", "300")
            pw("mousedown")
            pw("mousemove", "420", "340")
            pw("mouseup")
            time.sleep(2)  # let the glide finish

        idle = lambda: time.sleep(2)  # noqa: E731
        counts = [draws_during(f) for f in (idle, drag, idle, lambda: (pw("set-color-scheme", "dark"), time.sleep(1)))]
        print("draws idle / dragging / idle / theme switch:", counts)
        assert counts[0] == 0 and counts[1] > 0 and counts[2] == 0 and counts[3] > 0, counts

        pw("fill", "input[type=number] >> nth=2", "55", "--submit")
        wait_for(f"{size} !== '{first}' && {size}", "the slider change to rebuild the model")
        print("rebuilt:", js(size))

        pw("fill", "#feedback-note", "Make it 10 mm taller")
        pw("click", "#feedback-btn")
        status = wait_for("document.getElementById('feedback-status').textContent", "the copy status")
        assert status.startswith("Copied."), status
        pw("click", "#feedback-note")
        pw("press", "ControlOrMeta+a")
        pw("press", "ControlOrMeta+v")
        pasted = js("document.getElementById('feedback-note').value")
        assert "Make it 10 mm taller" in pasted and "(inner_height): 55" in pasted, pasted
        print("copied and pasted:", pasted.splitlines()[0])

        for fmt in ("scad", "stl", "3mf"):
            pw("click", f"#dl-{fmt}")
        end = time.monotonic() + 40
        while time.monotonic() < end:
            files = {p.suffix: p.stat().st_size for p in tmp.glob(".playwright-cli/*") if p.suffix in (".scad", ".stl", ".3mf")}
            if len(files) == 3 and all(files.values()):
                break
            pw("snapshot")
            time.sleep(0.5)
        assert len(files) == 3 and all(files.values()), files
        print("downloaded:", files)

        workspace.save_model("Demo box", source.replace("inner_height = 40", "inner_height = 70"))
        wait_for(f"{size}.endsWith('72 mm')", "the page to pick up the AI's new version")
        print("page updated itself:", js(size))

        try:
            errors = pw("console", "error")
        except subprocess.TimeoutExpired:
            # Is it the page or the CLI? A frozen page can't answer this either.
            print("console command hung; page still answers:", js("document.title"), flush=True)
            errors = pw("console", "error")
        assert "Errors: 0" in errors, errors
        print("no console errors")
        if shot := os.environ.get("SCREENSHOT"):
            pw("screenshot", f"--filename={Path(shot).resolve()}")
    finally:
        subprocess.run([npx, "-y", CLI, "-s=pf-e2e", "close"], cwd=tmp, capture_output=True)
    print("viewer OK")


if __name__ == "__main__":
    main()
