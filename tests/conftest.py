import pytest

from printforge import openscad


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Keep every test out of the real ~/PrintForge and never open a browser."""
    monkeypatch.setenv("PRINTFORGE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PRINTFORGE_NO_BROWSER", "1")
    return tmp_path / "home"


def has_openscad() -> bool:
    try:
        openscad.find_openscad()
        return True
    except openscad.OpenSCADNotFound:
        return False


needs_openscad = pytest.mark.skipif(not has_openscad(), reason="OpenSCAD is not installed")


@pytest.fixture(autouse=True)
def no_real_claude_cli(monkeypatch):
    """`printforge setup --yes` would run `claude mcp add --scope user` against
    the real Claude Code config. Hide the CLI so tests never do that."""
    from printforge import setup_wizard

    monkeypatch.setattr(setup_wizard, "_claude_cli", lambda: None)


@pytest.fixture(autouse=True)
def _shortcut_in_tmp(tmp_path, monkeypatch):
    """`printforge setup` must never write into the real ~/.local/bin."""
    from printforge import setup_wizard

    monkeypatch.setattr(setup_wizard, "_shortcut_path", lambda: tmp_path / "bin" / "printforge")
