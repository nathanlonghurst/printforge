import json
import shutil
from pathlib import Path
import subprocess
import sys

import pytest

from printforge import __version__, cli
from printforge import openscad as openscad_mod

HAS_OPENSCAD = True
try:
    openscad_mod.find_openscad()
except openscad_mod.OpenSCADNotFound:
    HAS_OPENSCAD = False


def run_cli(args, capsys):
    """Run cli.main() in-process and capture stdout/stderr + exit code."""
    code = 0
    try:
        cli.main(args)
    except SystemExit as exc:
        code = exc.code or 0
    out = capsys.readouterr()
    return code, out.out, out.err


def test_version(capsys):
    code, out, _ = run_cli(["--version"], capsys)
    assert code == 0
    assert out.strip() == __version__


def test_doctor_json_returns_valid_json_with_openscad_section(capsys):
    code, out, _ = run_cli(["doctor", "--json"], capsys)
    data = json.loads(out)
    assert "openscad" in data
    assert "found" in data["openscad"]
    assert "printforge_version" in data
    assert "python_version" in data
    assert "ai_apps" in data
    assert code in (0, 1)


def test_doctor_text_runs(capsys):
    code, out, _ = run_cli(["doctor"], capsys)
    assert "PrintForge" in out
    assert code in (0, 1)


@pytest.mark.skipif(not HAS_OPENSCAD, reason="OpenSCAD not installed")
def test_doctor_json_ok_when_openscad_present(capsys):
    code, out, _ = run_cli(["doctor", "--json"], capsys)
    data = json.loads(out)
    assert data["openscad"]["found"] is True
    assert data["openscad"]["version"]
    assert code == 0
    assert data["test_build"]["ok"] is True


def test_setup_yes_dry_run_changes_nothing(tmp_path, monkeypatch, capsys):
    claude_cfg = tmp_path / "claude_desktop_config.json"
    cursor_cfg = tmp_path / "cursor_mcp.json"
    monkeypatch.setenv("PRINTFORGE_CLAUDE_CONFIG", str(claude_cfg))
    monkeypatch.setenv("PRINTFORGE_CURSOR_CONFIG", str(cursor_cfg))
    monkeypatch.setenv("PRINTFORGE_HOME", str(tmp_path / "home"))

    code, out, _ = run_cli(["setup", "--yes", "--dry-run"], capsys)

    assert not claude_cfg.exists()
    assert not cursor_cfg.exists()
    assert "dry-run" in out.lower()
    assert code in (0, 1)


def test_setup_yes_preserves_other_servers_and_writes_backup(tmp_path, monkeypatch, capsys):
    claude_cfg = tmp_path / "claude_desktop_config.json"
    claude_cfg.write_text(
        json.dumps({"mcpServers": {"other-server": {"command": "foo", "args": ["bar"]}}}),
        encoding="utf8",
    )
    cursor_cfg = tmp_path / "does-not-exist" / "mcp.json"
    monkeypatch.setenv("PRINTFORGE_CLAUDE_CONFIG", str(claude_cfg))
    monkeypatch.setenv("PRINTFORGE_CURSOR_CONFIG", str(cursor_cfg))
    monkeypatch.setenv("PRINTFORGE_HOME", str(tmp_path / "home"))

    code, out, _ = run_cli(["setup", "--yes"], capsys)

    data = json.loads(claude_cfg.read_text(encoding="utf8"))
    assert "other-server" in data["mcpServers"]
    assert data["mcpServers"]["other-server"] == {"command": "foo", "args": ["bar"]}
    assert "printforge" in data["mcpServers"]

    backups = list(tmp_path.glob("claude_desktop_config.json.*.bak"))
    assert len(backups) == 1
    backup_data = json.loads(backups[0].read_text(encoding="utf8"))
    assert "other-server" in backup_data["mcpServers"]
    assert "printforge" not in backup_data["mcpServers"]


def test_setup_yes_is_idempotent(tmp_path, monkeypatch, capsys):
    claude_cfg = tmp_path / "claude_desktop_config.json"
    cursor_cfg = tmp_path / "cursor_mcp.json"
    monkeypatch.setenv("PRINTFORGE_CLAUDE_CONFIG", str(claude_cfg))
    monkeypatch.setenv("PRINTFORGE_CURSOR_CONFIG", str(cursor_cfg))
    monkeypatch.setenv("PRINTFORGE_HOME", str(tmp_path / "home"))

    run_cli(["setup", "--yes"], capsys)
    first = json.loads(claude_cfg.read_text(encoding="utf8"))

    run_cli(["setup", "--yes"], capsys)
    second = json.loads(claude_cfg.read_text(encoding="utf8"))

    assert first == second
    # Same launcher both times -> no new backup on the second run.
    backups = list(tmp_path.glob("claude_desktop_config.json.*.bak"))
    assert len(backups) <= 1


def test_serve_path_never_prints_to_stdout_on_mcp_initialize(tmp_path):
    if not HAS_OPENSCAD:
        pytest.skip("OpenSCAD not installed")
    request = (
        '{"jsonrpc":"2.0","id":1,"method":"initialize","params":'
        '{"protocolVersion":"2025-06-18","capabilities":{},'
        '"clientInfo":{"name":"t","version":"1"}}}\n'
    )
    proc = subprocess.run(
        [sys.executable, "-m", "printforge.cli"],
        input=request,
        capture_output=True,
        text=True,
        timeout=15,
    )
    first_line = proc.stdout.splitlines()[0] if proc.stdout.strip() else ""
    assert first_line, f"no stdout produced; stderr was: {proc.stderr}"
    json.loads(first_line)  # must parse as JSON-RPC, not log text


def test_setup_local_adds_dev_entry_beside_published_one(tmp_path, monkeypatch, capsys):
    claude_cfg = tmp_path / "claude_desktop_config.json"
    monkeypatch.setenv("PRINTFORGE_CLAUDE_CONFIG", str(claude_cfg))
    monkeypatch.setenv("PRINTFORGE_CURSOR_CONFIG", str(tmp_path / "nope" / "mcp.json"))

    run_cli(["setup", "--yes"], capsys)
    published = json.loads(claude_cfg.read_text(encoding="utf8"))["mcpServers"]["printforge"]

    checkout = tmp_path / "checkout"
    checkout.mkdir()
    run_cli(["setup", "--yes", "--local", str(checkout)], capsys)
    servers = json.loads(claude_cfg.read_text(encoding="utf8"))["mcpServers"]

    assert servers["printforge"] == published
    dev = servers["printforge-dev"]
    assert Path(dev["command"]).stem == "uv"
    assert Path(dev["command"]).is_absolute()
    assert dev["args"] == ["--directory", str(checkout.resolve()), "run", "printforge"]


def test_setup_claude_code_uses_dev_name_and_replaces_old_entry(tmp_path, monkeypatch, capsys):
    from printforge import setup_wizard

    monkeypatch.setenv("PRINTFORGE_CLAUDE_CONFIG", str(tmp_path / "claude.json"))
    monkeypatch.setenv("PRINTFORGE_CURSOR_CONFIG", str(tmp_path / "nope" / "mcp.json"))
    monkeypatch.setattr(setup_wizard, "_claude_cli", lambda: "/fake/claude")
    calls = []
    real_run = subprocess.run

    def fake_run(argv, **kw):
        if argv[0] == "/fake/claude":
            calls.append(argv)
            return None
        return real_run(argv, **kw)

    monkeypatch.setattr(subprocess, "run", fake_run)

    run_cli(["setup", "--yes", "--local", str(tmp_path)], capsys)

    assert calls[0] == ["/fake/claude", "mcp", "remove", "--scope", "user", "printforge-dev"]
    assert calls[1][:6] == ["/fake/claude", "mcp", "add", "--scope", "user", "printforge-dev"]
    assert calls[1][6] == "--" and Path(calls[1][7]).stem == "uv"
    assert calls[1][8:] == ["--directory", str(tmp_path.resolve()), "run", "printforge"]


def test_uninstall_removes_only_printforge_entries(tmp_path, monkeypatch, capsys):
    claude_cfg = tmp_path / "claude_desktop_config.json"
    claude_cfg.write_text(json.dumps({"mcpServers": {
        "other": {"command": "x"}, "printforge": {"command": "uvx"}, "printforge-dev": {"command": "uv"},
    }}), encoding="utf8")
    monkeypatch.setenv("PRINTFORGE_CLAUDE_CONFIG", str(claude_cfg))
    monkeypatch.setenv("PRINTFORGE_CURSOR_CONFIG", str(tmp_path / "nope" / "mcp.json"))

    code, out, _ = run_cli(["uninstall"], capsys)

    assert code == 0
    assert json.loads(claude_cfg.read_text(encoding="utf8"))["mcpServers"] == {"other": {"command": "x"}}
    assert "removed printforge, printforge-dev" in out
    code, out, _ = run_cli(["uninstall"], capsys)
    assert "Nothing to remove" in out


@pytest.mark.skipif(sys.platform == "win32", reason="runs a shell script")
def test_shortcut_runs_and_is_removed(tmp_path):
    from printforge import setup_wizard

    printer = setup_wizard.Printer(dry_run=False)
    path = setup_wizard._shortcut_path()
    setup_wizard._setup_shortcut(printer, {"command": sys.executable, "args": ["-m", "printforge.cli"]}, assume_yes=True)
    out = subprocess.run([str(path), "--version"], capture_output=True, text=True)
    assert out.stdout.strip() == __version__

    path.write_text("#!/bin/sh\necho mine\n")  # somebody else's command
    setup_wizard._setup_shortcut(printer, {"command": "x", "args": []}, assume_yes=True)
    assert "mine" in path.read_text()
