import pytest

from printforge import __version__, update

SITE = "/x/archive-v0/abc/lib/python3.12/site-packages/printforge/update.py"
NEWER = "99.0.0"


def calls():
    log = {"run": [], "exec": []}

    def run(cmd, **kw):
        log["run"].append(cmd)

        class R:
            returncode = 0

        return R()

    def execv(path, cmd, env):
        log["exec"].append((cmd, env))

    return log, run, execv


def test_version_compare():
    assert update.is_newer("0.2.10", "0.2.9")
    assert not update.is_newer("0.2.1", "0.2.1")
    assert not update.is_newer("0.3.0rc1", "0.2.1")  # pre-releases are never auto-installed
    assert not update.is_newer("", "0.2.1")


def test_only_uvx_installs_check():
    env = {"UV": "/bin/uv"}
    assert update.should_check(env, SITE)
    assert not update.should_check(env, "/Users/me/printforge/src/printforge/update.py")  # local checkout
    assert not update.should_check({}, SITE)  # not started by uv
    assert not update.should_check({**env, "PRINTFORGE_NO_UPDATE": "1"}, SITE)
    assert not update.should_check({**env, "PRINTFORGE_UPDATED": "1"}, SITE)  # no loops


def test_hands_off_to_newer_version():
    log, run, execv = calls()
    update.maybe_hand_off(["--http"], env={"UV": "/bin/uv"}, module_file=SITE,
                          latest=lambda: NEWER, run=run, execv=execv, windows=False)
    assert log["run"] == [["/bin/uv", "tool", "run", "--refresh-package", "printforge", f"printforge=={NEWER}", "--version"]]
    cmd, env = log["exec"][0]
    assert cmd == ["/bin/uv", "tool", "run", f"printforge=={NEWER}", "--http"]
    assert env["PRINTFORGE_UPDATED"] == "1"


def test_windows_hand_off_runs_a_child_and_passes_on_its_exit_code():
    log, run, execv = calls()
    with pytest.raises(SystemExit) as exit_info:
        update.maybe_hand_off(["--http"], env={"UV": "uv.exe"}, module_file=SITE,
                              latest=lambda: NEWER, run=run, execv=execv, windows=True)
    assert exit_info.value.code == 0 and not log["exec"]
    assert log["run"][-1] == ["uv.exe", "tool", "run", f"printforge=={NEWER}", "--http"]


def test_stays_put_offline_or_current_or_download_fails():
    for latest in (lambda: None, lambda: __version__):
        log, run, execv = calls()
        update.maybe_hand_off([], env={"UV": "/bin/uv"}, module_file=SITE, latest=latest, run=run, execv=execv)
        assert not log["run"] and not log["exec"]

    def failing_run(cmd, **kw):
        raise OSError("network")

    log, _, execv = calls()
    update.maybe_hand_off([], env={"UV": "/bin/uv"}, module_file=SITE,
                          latest=lambda: NEWER, run=failing_run, execv=execv)
    assert not log["exec"]


def test_pypi_unreachable_returns_none(monkeypatch):
    def boom(*a, **k):
        raise OSError("offline")

    monkeypatch.setattr(update.urllib.request, "urlopen", boom)
    assert update.latest_on_pypi() is None
