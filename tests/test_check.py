import struct

import pytest
from conftest import needs_openscad

from printforge import check, stl


@needs_openscad
def test_good_model_builds_and_measures():
    report = check.check("w = 20; // [10:40]\ncube([w, 10, 5]);")
    assert report.ok, report.problems
    assert report.size_mm == {"x": 20.0, "y": 10.0, "z": 5.0}
    assert report.facets > 0 and report.stl.startswith(b"solid")
    assert report.parameters[0]["name"] == "w"


@needs_openscad
def test_values_are_applied():
    assert check.check("w = 20; // [10:40]\ncube([w, 10, 5]);", {"w": 30}).size_mm["x"] == 30.0
    bad = check.check("w = 20; // [10:40]\ncube([w, 10, 5]);", {"w": 300})
    assert not bad.ok and "outside its range" in bad.problems[0]


@needs_openscad
def test_syntax_error_has_fix_and_excerpt():
    report = check.check("cube(1);\nx = ;\ncube(3);")
    assert not report.ok
    assert any(p.startswith("Fix:") for p in report.problems)
    assert "| x = ;" in report.source_excerpt
    assert "/var/" not in " ".join(report.problems) and "/tmp" not in " ".join(report.problems)


@needs_openscad
def test_silent_failures_are_errors():
    assert not check.check("cube(1);\nnot_a_module();").ok
    assert not check.check("cube(x);").ok
    two_d = check.check("square(10);")
    assert not two_d.ok


@needs_openscad
def test_printability_hints():
    assert any("larger than" in h for h in check.check("cube([300, 10, 10]);").hints)
    assert any("z = -5" in h for h in check.check("translate([0,0,-5]) cube(10);").hints)
    assert any("thinner" in h for h in check.check("cube([10, 10, 0.2]);").hints)


@needs_openscad
def test_rule_problems_skip_the_build():
    report = check.check("include <x.scad>\ncube(1);")
    assert not report.ok and report.size_mm is None


def test_binary_stl_measure():
    tri = struct.pack("<12fH", 0, 0, 1, 0, 0, 0, 5, 0, 0, 0, 7, 2, 0)
    data = b"\0" * 80 + struct.pack("<I", 1) + tri
    mesh = stl.measure(data)
    assert mesh.facets == 1 and mesh.size == (5.0, 7.0, 2.0)


def test_build_retries_when_openscad_crashes(tmp_path, monkeypatch):
    """Some OpenSCAD snapshots segfault at random; one crash must not fail a build."""
    import os
    import stat
    import sys

    from printforge import openscad

    if sys.platform == "win32":
        pytest.skip("fake OpenSCAD is a shell script")
    marker = tmp_path / "crashed-once"
    fake = tmp_path / "openscad"
    fake.write_text(
        "#!/bin/sh\n"
        'case "$1" in --help|--version) echo "OpenSCAD version 0"; exit 0;; esac\n'
        f'if [ ! -e "{marker}" ]; then touch "{marker}"; kill -SEGV $$; fi\n'
        'while [ "$1" != "-o" ]; do shift; done\n'
        'printf "solid x\\nendsolid x\\n" > "$2"\n'
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("OPENSCAD_BIN", str(fake))
    for fn in (openscad.find_openscad, openscad.version, openscad.fast_flags, openscad._help_text):
        fn.cache_clear()
    try:
        result = openscad.build("cube(1);")
        assert result.data.startswith(b"solid")
        assert marker.exists()
    finally:
        monkeypatch.delenv("OPENSCAD_BIN")
        for fn in (openscad.find_openscad, openscad.version, openscad.fast_flags, openscad._help_text):
            fn.cache_clear()
