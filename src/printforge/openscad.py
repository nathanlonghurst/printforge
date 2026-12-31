"""Find and run the OpenSCAD program.

Every call writes the source into a fresh temp folder and runs OpenSCAD there,
so relative paths in a model can't reach the user's files and concurrent
builds can't collide.
"""

import functools
import glob
import os
import platform
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import diagnose

DEFAULT_TIMEOUT = 60

# Three-quarter view from above shows top, front and side together, so
# asymmetry and missing features are visible in one frame.
CAMERA_VIEWS = {
    "iso": "0,0,0,55,0,25,0",
    "front": "0,0,0,90,0,0,0",
    "back": "0,0,0,90,0,180,0",
    "side": "0,0,0,90,0,90,0",
    "top": "0,0,0,0,0,0,0",
    "bottom": "0,0,0,180,0,0,0",
}


class OpenSCADNotFound(RuntimeError):
    pass


class BuildError(RuntimeError):
    def __init__(self, message: str, stderr: str = "", timed_out: bool = False):
        super().__init__(message)
        self.stderr = stderr
        self.timed_out = timed_out


@dataclass
class BuildResult:
    data: bytes
    stderr: str
    seconds: float
    warnings: list[str] = field(default_factory=list)
    also: dict[str, bytes] = field(default_factory=dict)  # extra formats from the same run


def install_help() -> str:
    system = platform.system()
    if system == "Darwin":
        how = (
            "macOS: `brew install --cask openscad@snapshot` (the stable `openscad` cask is "
            "disabled in Homebrew), or download from https://openscad.org/downloads.html"
        )
    elif system == "Windows":
        how = "Windows: `winget install OpenSCAD.OpenSCAD.Nightly`, or download from https://openscad.org/downloads.html"
    else:
        how = (
            "Linux: `sudo apt install openscad` (Debian/Ubuntu), `sudo dnf install openscad` "
            "(Fedora), or the AppImage from https://openscad.org/downloads.html"
        )
    return (
        "OpenSCAD is not installed, or PrintForge can't find it. "
        f"Install it - {how} - then restart your AI app. "
        "If it is installed somewhere unusual, set OPENSCAD_BIN to the program's full path. "
        "`printforge setup` walks through all of this."
    )


def _candidates() -> list[str]:
    found = []
    if env := os.environ.get("OPENSCAD_BIN"):
        found.append(env)
    for name in ("openscad", "openscad-nightly", "OpenSCAD"):
        if path := shutil.which(name):
            found.append(path)
    system = platform.system()
    if system == "Darwin":
        for app in ["/Applications/OpenSCAD.app", *sorted(glob.glob("/Applications/OpenSCAD*.app"))]:
            found.append(f"{app}/Contents/MacOS/OpenSCAD")
        found.append(os.path.expanduser("~/Applications/OpenSCAD.app/Contents/MacOS/OpenSCAD"))
    elif system == "Windows":
        bases = (os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        # Nightly first: the stable 2021.01 has no Manifold and is far slower.
        for folder in ("OpenSCAD (Nightly)", "OpenSCAD"):
            for base in bases:
                # openscad.com is the console build: its output can be captured.
                found.append(os.path.join(base, folder, "openscad.com"))
                found.append(os.path.join(base, folder, "openscad.exe"))
    return found


@functools.cache
def find_openscad() -> str:
    for candidate in _candidates():
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise OpenSCADNotFound(install_help())


@functools.cache
def _help_text() -> str:
    try:
        result = subprocess.run([find_openscad(), "--help"], capture_output=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (result.stdout + result.stderr).decode("utf8", errors="replace")


@functools.cache
def version() -> str:
    result = subprocess.run([find_openscad(), "--version"], capture_output=True, timeout=20)
    text = (result.stdout + result.stderr).decode("utf8", errors="replace").strip()
    return text.removeprefix("OpenSCAD version ").strip()


@functools.cache
def fast_flags() -> tuple[str, ...]:
    """Manifold is often 10-100x faster than CGAL. Newer builds take
    `--backend=manifold`; 2023-2024 snapshots took `--enable=manifold`;
    2021.01 has neither."""
    text = _help_text()
    if "--backend" in text and "anifold" in text:
        return ("--backend=manifold",)
    if "manifold" in text:
        return ("--enable=manifold",)
    return ()


@functools.cache
def _keep_parts_flags() -> tuple[str, ...]:
    """Export top-level shapes as separate solids instead of one merged one."""
    return ("--enable=lazy-union",) if "lazy-union" in _help_text() else ()


def _needs_virtual_display() -> bool:
    return platform.system() == "Linux" and not os.environ.get("DISPLAY") and shutil.which("xvfb-run") is not None


CRASH_RETRIES = 2


def _crashed(returncode: int) -> bool:
    """Killed by a signal (POSIX: negative) or an NTSTATUS crash code on Windows
    (0xC0000005 access violation etc.)."""
    return returncode < 0 or returncode >= 0xC0000000


def _run(
    source: str, suffix: str, extra: list[str], timeout: float, also: tuple[str, ...] = (), files: dict[str, bytes] | None = None
) -> BuildResult:
    exe = find_openscad()
    with tempfile.TemporaryDirectory(prefix="printforge-") as tmp:
        src = Path(tmp) / "model.scad"
        out = Path(tmp) / f"out{suffix}"
        src.write_text(source, encoding="utf8")
        for file, data in (files or {}).items():
            Path(tmp, file).write_bytes(data)
        cmd = [exe, *fast_flags(), *extra, "-o", str(out)]
        for fmt in also:
            cmd += ["-o", str(Path(tmp) / f"also.{fmt}")]
        cmd.append(str(src))
        if suffix == ".png" and _needs_virtual_display():
            cmd = ["xvfb-run", "-a", *cmd]
        started = time.monotonic()
        for attempt in range(CRASH_RETRIES + 1):
            try:
                proc = subprocess.run(cmd, capture_output=True, timeout=timeout, cwd=tmp)
            except subprocess.TimeoutExpired as exc:
                raise BuildError(
                    f"OpenSCAD did not finish within {timeout:g}s. The model is too expensive: "
                    "lower $fn, reduce loop counts, or avoid minkowski()/hull() over many parts.",
                    timed_out=True,
                ) from exc
            # Recent OpenSCAD snapshots occasionally segfault on models that build
            # fine on the next try; a crash (killed by a signal) is worth a retry.
            if not _crashed(proc.returncode):
                break
        seconds = time.monotonic() - started
        stderr = (proc.stdout + proc.stderr).decode("utf8", errors="replace")
        # Temp paths mean nothing to the model; the line numbers are what matter.
        stderr = stderr.replace(str(src), "model.scad").replace(tmp + os.sep, "")
        # OpenSCAD can exit 0 having written nothing, so trust the file, not the code.
        if proc.returncode != 0 or not out.exists() or out.stat().st_size == 0:
            if _crashed(proc.returncode):
                why = f"OpenSCAD crashed (code {proc.returncode}) while building the model, even after retrying."
            elif proc.returncode != 0:
                why = f"OpenSCAD could not build the model (exit code {proc.returncode})."
            else:
                why = "OpenSCAD finished but wrote no output."
            raise BuildError(why, stderr=stderr)
        extras = {fmt: path.read_bytes() for fmt in also if (path := Path(tmp) / f"also.{fmt}").exists()}
        return BuildResult(out.read_bytes(), stderr, round(seconds, 2), diagnose.other_warnings(stderr), extras)


def build(
    source: str,
    fmt: str = "stl",
    timeout: float = DEFAULT_TIMEOUT,
    also: tuple[str, ...] = (),
    keep_parts: bool = False,
    files: dict[str, bytes] | None = None,
    binary: bool = False,
) -> BuildResult:
    """Compile to a mesh. fmt is 'stl' (binary is not portable across versions,
    so ASCII) or '3mf'. also: more formats to write in the same run.
    files: meshes our own code (never the user's) may import by name.
    binary: exact STL coordinates, for meshes that are only read back here."""
    extra = [*(_keep_parts_flags() if keep_parts else ()), *(("--export-format", "binstl") if binary else ())]
    return _run(source, f".{fmt}", extra, timeout, also, files)


def render_mesh_png(mesh, view: str = "iso", size: int = 512, timeout: float = DEFAULT_TIMEOUT) -> bytes:
    """Picture of an already-built mesh: STL bytes, or colormesh Parts to keep
    their colors. Much cheaper than render_png on a heavy model, because
    OpenSCAD only has to draw the triangles, not rebuild them."""
    from . import colormesh

    colored = not isinstance(mesh, bytes)
    files = {"mesh0.stl": mesh}
    scene = 'import("mesh0.stl");\n'
    if colored:
        files = {f"mesh{i}.stl": colormesh.to_stl([part]) for i, part in enumerate(mesh)}
        scene = "".join(f'color("{part.color or "#8FB4FF"}") import("mesh{i}.stl");\n' for i, part in enumerate(mesh))
    camera = CAMERA_VIEWS.get(view, CAMERA_VIEWS["iso"])
    exe = find_openscad()
    with tempfile.TemporaryDirectory(prefix="printforge-") as tmp:
        for file, data in files.items():
            Path(tmp, file).write_bytes(data)
        src = Path(tmp) / "view.scad"
        src.write_text(scene, encoding="utf8")
        out = Path(tmp) / "out.png"
        # One color's triangles are an open shell, which --render refuses; the preview draws it fine.
        cmd = [exe, *fast_flags(), *([] if colored else ["--render"]), f"--imgsize={size},{size}", "--autocenter", "--viewall",
               "--colorscheme=Tomorrow", f"--camera={camera}", "-o", str(out), str(src)]
        if _needs_virtual_display():
            cmd = ["xvfb-run", "-a", *cmd]
        for _ in range(CRASH_RETRIES + 1):
            try:
                proc = subprocess.run(cmd, capture_output=True, timeout=timeout, cwd=tmp)
            except subprocess.TimeoutExpired as exc:
                raise BuildError(f"Drawing the {view} picture took longer than {timeout:g}s.") from exc
            if not _crashed(proc.returncode):
                break
        if proc.returncode != 0 or not out.exists() or out.stat().st_size == 0:
            stderr = (proc.stdout + proc.stderr).decode("utf8", errors="replace")
            raise BuildError(f"OpenSCAD could not draw the {view} picture (exit code {proc.returncode}).", stderr=stderr)
        return out.read_bytes()


def render_png(source: str, view: str = "iso", size: int = 640, timeout: float = DEFAULT_TIMEOUT) -> BuildResult:
    camera = CAMERA_VIEWS.get(view, CAMERA_VIEWS["iso"])
    extra = [
        "--render",
        f"--imgsize={size},{size}",
        "--autocenter",
        "--viewall",
        "--colorscheme=Tomorrow",
        f"--camera={camera}",
    ]
    return _run(source, ".png", extra, timeout)
