"""`printforge doctor` and `printforge setup`.

Both commands print to stdout freely - they are never run on the stdio-server
path (see cli.py), so nothing here risks corrupting the MCP channel.
"""

from __future__ import annotations

import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, openscad, workspace


# ---------------------------------------------------------------------------
# doctor
# ---------------------------------------------------------------------------

def _openscad_report() -> dict:
    out: dict = {"found": False, "path": None, "version": None, "manifold": None, "error": None}
    try:
        path = openscad.find_openscad()
    except openscad.OpenSCADNotFound as exc:
        out["error"] = str(exc)
        return out
    out["found"] = True
    out["path"] = path
    try:
        out["version"] = openscad.version()
    except Exception as exc:  # pragma: no cover - defensive
        out["error"] = f"found openscad but `--version` failed: {exc}"
        return out
    try:
        flags = openscad.fast_flags()
        out["manifold"] = bool(flags)
        out["fast_flags"] = list(flags)
    except Exception as exc:  # pragma: no cover - defensive
        out["error"] = f"could not detect Manifold support: {exc}"
    return out


def _build_report() -> dict:
    from . import check as check_mod

    out: dict = {"ok": False, "seconds": None, "error": None}
    try:
        report = check_mod.check("cube(10);")
    except openscad.OpenSCADNotFound as exc:
        out["error"] = str(exc)
        return out
    out["ok"] = report.ok
    out["seconds"] = report.build_seconds
    if not report.ok:
        out["error"] = "; ".join(report.problems) or "unknown build failure"
    return out


def _png_report() -> dict:
    out: dict = {"ok": False, "seconds": None, "error": None}
    try:
        result = openscad.render_png("cube(10);")
    except openscad.OpenSCADNotFound as exc:
        out["error"] = str(exc)
        return out
    except openscad.BuildError as exc:
        out["error"] = str(exc)
        if platform.system() == "Linux":
            out["hint"] = (
                "On Linux without a display, PNG rendering needs a virtual display. "
                "Install xvfb (e.g. `sudo apt-get install xvfb`) and PrintForge will use "
                "`xvfb-run` automatically, or run under an existing X/Wayland session."
            )
        return out
    out["ok"] = True
    out["seconds"] = result.seconds
    return out


def _ai_app_configs() -> dict:
    """Which known AI app config files exist and whether they already have a
    printforge entry."""
    out = {}
    for app_name, path in _known_config_paths().items():
        entry = {"config_path": str(path), "exists": path.exists(),
                 "has_printforge": False, "has_printforge_dev": False}
        if entry["exists"]:
            try:
                data = json.loads(path.read_text(encoding="utf8"))
                servers = data.get("mcpServers", {})
                entry["has_printforge"] = SERVER_NAME in servers
                entry["has_printforge_dev"] = DEV_SERVER_NAME in servers
            except Exception:
                entry["error"] = "could not parse config file as JSON"
        out[app_name] = entry
    return out


def doctor_report() -> dict:
    report = {
        "printforge_version": __version__,
        "python_version": platform.python_version(),
        "platform": platform.system(),
        "openscad": _openscad_report(),
        "models_home": str(workspace.home()),
        "ai_apps": _ai_app_configs(),
    }
    if report["openscad"]["found"]:
        report["test_build"] = _build_report()
        report["test_png"] = _png_report()
    else:
        report["test_build"] = {"ok": False, "error": "skipped: OpenSCAD not found"}
        report["test_png"] = {"ok": False, "error": "skipped: OpenSCAD not found"}
    report["ok"] = bool(
        report["openscad"]["found"] and report["test_build"]["ok"]
    )
    return report


def _format_doctor_text(report: dict) -> str:
    lines = []
    lines.append(f"PrintForge {report['printforge_version']}")
    lines.append(f"Python {report['python_version']} on {report['platform']}")
    lines.append("")

    osd = report["openscad"]
    lines.append("OpenSCAD:")
    if osd["found"]:
        lines.append(f"  found: {osd['path']}")
        lines.append(f"  version: {osd['version']}")
        manifold = osd.get("manifold")
        if manifold:
            lines.append(f"  Manifold backend: yes ({', '.join(osd.get('fast_flags', []))})")
        elif manifold is False:
            lines.append("  Manifold backend: no (older OpenSCAD - builds work but are slower)")
        else:
            lines.append(f"  Manifold backend: unknown ({osd.get('error')})")
    else:
        lines.append("  NOT FOUND")
        lines.append(f"  {osd['error']}")
    lines.append("")

    build = report["test_build"]
    lines.append("Test build (cube(10);):")
    if build["ok"]:
        lines.append(f"  ok, {build['seconds']}s")
    else:
        lines.append(f"  FAILED: {build['error']}")
    lines.append("")

    png = report["test_png"]
    lines.append("Test PNG render:")
    if png["ok"]:
        lines.append(f"  ok, {png['seconds']}s")
    else:
        lines.append(f"  FAILED: {png['error']}")
        if png.get("hint"):
            lines.append(f"  hint: {png['hint']}")
    lines.append("")

    lines.append(f"Models folder: {report['models_home']}")
    lines.append("")

    lines.append("AI app configs:")
    for app, info in report["ai_apps"].items():
        if not info["exists"]:
            state = "not found"
        elif info.get("error"):
            state = f"exists, but {info['error']}"
        else:
            names = [n for n, key in ((SERVER_NAME, "has_printforge"), (DEV_SERVER_NAME, "has_printforge_dev")) if info.get(key)]
            state = f"has {' and '.join(names)}" if names else "exists, no printforge entry yet"
        lines.append(f"  {app}: {state} ({info['config_path']})")
    lines.append("")

    lines.append("Overall: OK" if report["ok"] else "Overall: PROBLEMS FOUND")
    return "\n".join(lines)


def run_doctor(as_json: bool) -> int:
    report = doctor_report()
    if as_json:
        print(json.dumps(report, indent=2))
    else:
        print(_format_doctor_text(report))
    return 0 if report["ok"] else 1


# ---------------------------------------------------------------------------
# AI app config paths (overridable for tests)
# ---------------------------------------------------------------------------

def _claude_desktop_config_path() -> Path:
    if env := os.environ.get("PRINTFORGE_CLAUDE_CONFIG"):
        return Path(env).expanduser()
    system = platform.system()
    if system == "Darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    if system == "Windows":
        appdata = os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))
        return Path(appdata) / "Claude" / "claude_desktop_config.json"
    return Path.home() / ".config" / "Claude" / "claude_desktop_config.json"


def _cursor_config_path() -> Path:
    if env := os.environ.get("PRINTFORGE_CURSOR_CONFIG"):
        return Path(env).expanduser()
    return Path.home() / ".cursor" / "mcp.json"


def _known_config_paths() -> dict[str, Path]:
    return {
        "Claude Desktop": _claude_desktop_config_path(),
        "Cursor": _cursor_config_path(),
    }


# ---------------------------------------------------------------------------
# setup
# ---------------------------------------------------------------------------

class Printer:
    """Small helper so --dry-run and normal runs share one code path."""

    def __init__(self, dry_run: bool):
        self.dry_run = dry_run

    def say(self, msg: str = "") -> None:
        print(msg)

    def would(self, msg: str) -> None:
        print(f"[dry-run] would {msg}" if self.dry_run else msg)


def _ask(prompt: str, default: bool, assume_yes: bool) -> bool:
    if assume_yes:
        return default
    suffix = "[Y/n]" if default else "[y/N]"
    try:
        reply = input(f"{prompt} {suffix} ").strip().lower()
    except EOFError:
        return default
    if not reply:
        return default
    return reply in ("y", "yes")


def _ask_text(prompt: str, default: str, assume_yes: bool) -> str:
    if assume_yes:
        return default
    try:
        reply = input(f"{prompt} [{default}] ").strip()
    except EOFError:
        return default
    return reply or default


def _brew_available() -> bool:
    return shutil.which("brew") is not None


def _install_command_for_os() -> tuple[str, list[str] | None]:
    """Returns (human-readable description, argv to run or None if it must be
    done by hand)."""
    system = platform.system()
    if system == "Darwin":
        if _brew_available():
            return (
                "brew install --cask openscad@snapshot",
                ["brew", "install", "--cask", "openscad@snapshot"],
            )
        return (
            "Homebrew is not installed. Install OpenSCAD from "
            "https://openscad.org/downloads.html (the stable Homebrew cask is "
            "disabled, so if you do install brew, use `brew install --cask openscad@snapshot`).",
            None,
        )
    if system == "Windows":
        return ("winget install OpenSCAD.OpenSCAD.Nightly", ["winget", "install", "--exact", "--id", "OpenSCAD.OpenSCAD.Nightly"])
    # Linux - don't attempt sudo ourselves.
    pm_commands = {
        "apt": "sudo apt-get update && sudo apt-get install -y openscad",
        "dnf": "sudo dnf install -y openscad",
        "pacman": "sudo pacman -S --noconfirm openscad",
    }
    for pm, cmd in pm_commands.items():
        if shutil.which(pm):
            return (cmd, None)
    return (
        "No known package manager found. Download the AppImage from "
        "https://openscad.org/downloads.html",
        None,
    )


def _setup_openscad(printer: Printer, assume_yes: bool) -> None:
    printer.say("== OpenSCAD ==")
    try:
        path = openscad.find_openscad()
        printer.say(f"Found OpenSCAD at {path} (version {openscad.version()}).")
        return
    except openscad.OpenSCADNotFound:
        pass

    printer.say("OpenSCAD was not found.")
    desc, argv = _install_command_for_os()
    printer.say(f"Suggested install command: {desc}")

    if argv is None:
        printer.say("Please install it yourself, then re-run `printforge setup` (or `printforge doctor`).")
        printer.say("More info: https://openscad.org/downloads.html")
        return

    if printer.dry_run:
        printer.would(f"run: {' '.join(argv)}")
        return

    if not _ask(f"Run `{' '.join(argv)}` now?", default=True, assume_yes=assume_yes):
        printer.say("Skipped. Install it yourself, then re-run `printforge setup`.")
        return

    printer.say(f"Running: {' '.join(argv)}")
    try:
        subprocess.run(argv, check=False)
    except FileNotFoundError as exc:
        printer.say(f"Could not run the install command: {exc}")
        return

    openscad.find_openscad.cache_clear()
    openscad.version.cache_clear()
    openscad.fast_flags.cache_clear()
    try:
        path = openscad.find_openscad()
        printer.say(f"OpenSCAD is now installed at {path} (version {openscad.version()}).")
    except openscad.OpenSCADNotFound:
        printer.say("OpenSCAD still isn't found. You may need to restart your terminal, "
                     "or install it manually from https://openscad.org/downloads.html.")


SERVER_NAME = "printforge"
DEV_SERVER_NAME = "printforge-dev"


def _server_name(local: str | None) -> str:
    """A local checkout gets its own entry so it sits beside the published one
    instead of replacing it."""
    return DEV_SERVER_NAME if local else SERVER_NAME


def _claude_cli() -> str | None:
    """Path to the `claude` CLI, or None. Tests patch this so they never touch
    the real Claude Code config."""
    return shutil.which("claude")


def _launcher_argv(local: str | None) -> dict:
    # Full paths: Claude Desktop starts servers without the shell's PATH, so a
    # bare "uvx" in ~/.local/bin is often "not found" there.
    if local:
        return {"command": shutil.which("uv") or "uv", "args": ["--directory", local, "run", "printforge"]}
    if uvx := shutil.which("uvx"):
        return {"command": uvx, "args": ["printforge"]}
    exe = shutil.which("printforge") or str(Path(sys.argv[0]).resolve())
    return {"command": exe, "args": []}


def _load_json_config(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf8"))
    except Exception:
        return {}


def _backup_path(path: Path) -> Path:
    stamp = time.strftime("%Y%m%dT%H%M%S")
    return path.with_name(f"{path.name}.{stamp}.bak")


def _write_mcp_config(
    printer: Printer,
    app_label: str,
    path: Path,
    launcher: dict,
    assume_yes: bool,
    name: str = SERVER_NAME,
) -> bool:
    """Add/merge mcpServers.<name> into the JSON config at `path`. Returns
    True if the config was written (or would be, in dry-run)."""
    existing = _load_json_config(path)
    servers = existing.get("mcpServers", {})
    current = servers.get(name)

    if current == launcher:
        printer.say(f"{app_label}: already configured with the same launcher, nothing to do.")
        return False

    if current is not None:
        printer.say(f"{app_label}: an existing {name} entry was found:")
        printer.say(f"  {json.dumps(current)}")
        printer.say(f"  would be replaced with:")
        printer.say(f"  {json.dumps(launcher)}")
        if not _ask(f"Replace the {app_label} {name} entry?", default=True, assume_yes=assume_yes):
            printer.say(f"{app_label}: left unchanged.")
            return False

    if printer.dry_run:
        printer.would(f"write {path} with mcpServers.{name} = {json.dumps(launcher)}")
        return True

    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        backup = _backup_path(path)
        shutil.copy2(path, backup)
        printer.say(f"{app_label}: backed up existing config to {backup}")

    servers[name] = launcher
    existing["mcpServers"] = servers
    path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf8")
    printer.say(f"{app_label}: wrote {path}")
    return True


def _setup_claude_desktop(printer: Printer, launcher: dict, assume_yes: bool, name: str) -> None:
    printer.say("")
    printer.say("== Claude Desktop ==")
    path = _claude_desktop_config_path()
    if not _ask(f"Configure Claude Desktop ({path})?", default=True, assume_yes=assume_yes):
        printer.say("Skipped Claude Desktop.")
        return
    _write_mcp_config(printer, "Claude Desktop", path, launcher, assume_yes, name)


def _setup_claude_code(printer: Printer, launcher: dict, assume_yes: bool, name: str) -> None:
    printer.say("")
    printer.say("== Claude Code ==")
    claude_bin = _claude_cli()
    if not claude_bin:
        printer.say("The `claude` CLI was not found on PATH; skipping Claude Code.")
        return
    argv = [claude_bin, "mcp", "add", "--scope", "user", name, "--", launcher["command"], *launcher["args"]]
    printer.say(f"Suggested command: {' '.join(argv)}")
    if printer.dry_run:
        printer.would(f"run: {' '.join(argv)}")
        return
    if not _ask("Run this now to register PrintForge with Claude Code?", default=True, assume_yes=assume_yes):
        printer.say("Skipped Claude Code.")
        return
    # `claude mcp add` refuses a name that already exists, so drop any old
    # entry of the same name first (no output if there was none).
    subprocess.run([claude_bin, "mcp", "remove", "--scope", "user", name],
                   check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(argv, check=False)


def _setup_cursor(printer: Printer, launcher: dict, assume_yes: bool, name: str) -> None:
    printer.say("")
    printer.say("== Cursor ==")
    path = _cursor_config_path()
    if not path.parent.exists():
        printer.say(f"{path.parent} does not exist; Cursor doesn't seem to be installed here. Skipping.")
        return
    if not _ask(f"Configure Cursor ({path})?", default=True, assume_yes=assume_yes):
        printer.say("Skipped Cursor.")
        return
    _write_mcp_config(printer, "Cursor", path, launcher, assume_yes, name)


SHORTCUT_MARK = "Made by `printforge setup`"


def _shortcut_path() -> Path:
    """~/.local/bin is where uv puts its own commands, so it is on PATH already."""
    return Path.home() / ".local" / "bin" / ("printforge.cmd" if os.name == "nt" else "printforge")


def _setup_shortcut(printer: Printer, launcher: dict, assume_yes: bool) -> None:
    """A `printforge` command, so `printforge library` works from any terminal."""
    printer.say("")
    printer.say("== The printforge command ==")
    path = _shortcut_path()
    if path.exists() and SHORTCUT_MARK not in path.read_text(encoding="utf8", errors="replace"):
        printer.say(f"{path} is already there and wasn't made by this setup; leaving it alone.")
        return
    argv = [launcher["command"], *launcher["args"]]
    if printer.dry_run:
        printer.would(f"write {path}")
        return
    if not _ask("Add a `printforge` command, so `printforge library` opens your prints?", default=True, assume_yes=assume_yes):
        printer.say("Skipped the command.")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        path.write_text(f"@echo off\r\nrem {SHORTCUT_MARK}\r\n{subprocess.list2cmdline(argv)} %*\r\n", encoding="utf8", newline="")
    else:
        path.write_text(f'#!/bin/sh\n# {SHORTCUT_MARK}\nexec {shlex.join(argv)} "$@"\n', encoding="utf8")
        path.chmod(0o755)
    printer.say(f"Wrote {path}. Try: printforge library")
    if str(path.parent) not in os.environ.get("PATH", "").split(os.pathsep):
        printer.say(f"{path.parent} is not on your PATH yet. Run `uv tool update-shell`, then open a new terminal.")


def run_setup(assume_yes: bool, dry_run: bool, local: str | None) -> int:
    printer = Printer(dry_run)
    printer.say("PrintForge setup")
    printer.say("=================")
    printer.say("")

    _setup_openscad(printer, assume_yes)

    if local:
        local = str(Path(local).expanduser().resolve())
    launcher = _launcher_argv(local)
    name = _server_name(local)
    printer.say("")
    printer.say(f"Server name: {name}")
    printer.say(f"Launcher that will be used: {json.dumps(launcher)}")
    if local:
        printer.say(f"(Local checkout: registered as `{name}` so it sits beside the published `{SERVER_NAME}` entry.)")

    _setup_claude_desktop(printer, launcher, assume_yes, name)
    _setup_claude_code(printer, launcher, assume_yes, name)
    _setup_cursor(printer, launcher, assume_yes, name)
    _setup_shortcut(printer, launcher, assume_yes)

    printer.say("")
    printer.say("== Checking everything ==")
    report = doctor_report()
    printer.say(_format_doctor_text(report))

    printer.say("")
    printer.say("Next steps:")
    printer.say('  1. Restart Claude Desktop (quit fully, then reopen).')
    printer.say('  2. Ask it: "Use PrintForge to design a wall hook for a 20 mm rail."')

    return 0 if report["ok"] else 1


# ---------------------------------------------------------------------------
# uninstall
# ---------------------------------------------------------------------------

def run_uninstall(dry_run: bool = False) -> int:
    """Remove the printforge / printforge-dev entries from every AI app config.
    Leaves OpenSCAD, uv, cloudflared and ~/PrintForge alone."""
    printer = Printer(dry_run)
    names = (SERVER_NAME, DEV_SERVER_NAME)
    removed = 0
    for app_label, path in _known_config_paths().items():
        data = _load_json_config(path)
        servers = data.get("mcpServers", {})
        present = [n for n in names if n in servers]
        if not present:
            continue
        if dry_run:
            printer.would(f"remove {', '.join(present)} from {path}")
            removed += len(present)
            continue
        shutil.copy2(path, _backup_path(path))
        for n in present:
            del servers[n]
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf8")
        printer.say(f"{app_label}: removed {', '.join(present)}")
        removed += len(present)

    claude_bin = _claude_cli()
    if claude_bin:
        for n in names:
            if dry_run:
                printer.would(f"run: claude mcp remove --scope user {n}")
                continue
            res = subprocess.run([claude_bin, "mcp", "remove", "--scope", "user", n],
                                 check=False, capture_output=True)
            if res is not None and getattr(res, "returncode", 1) == 0:
                printer.say(f"Claude Code: removed {n}")
                removed += 1

    shortcut = _shortcut_path()
    if shortcut.exists() and SHORTCUT_MARK in shortcut.read_text(encoding="utf8", errors="replace"):
        if dry_run:
            printer.would(f"delete {shortcut}")
        else:
            shortcut.unlink()
            printer.say(f"Removed the printforge command ({shortcut})")
        removed += 1

    if removed:
        printer.say("")
        printer.say("Done. Restart your AI apps. Your models in "
                    f"{workspace.home()} were left alone; delete that folder if you like.")
    else:
        printer.say("PrintForge isn't set up in any AI app config. Nothing to remove.")
    return 0
