"""Every template file is a valid, checked, MakerWorld-compatible starter
model: it has the required header lines, parses, and builds clean through
check.check. Parametric templates must still build ok at every slider's min
and max value, one at a time."""

from pathlib import Path

import pytest
from conftest import needs_openscad

from printforge import check, params, server

TEMPLATES_DIR = Path(__file__).parent.parent / "src" / "printforge" / "templates"
TEMPLATE_PATHS = sorted(TEMPLATES_DIR.glob("*.scad"))
TEMPLATE_NAMES = [p.stem for p in TEMPLATE_PATHS]

REQUIRED_HEADER_PREFIXES = ("// title:", "// description:", "// tags:")


def _source(name: str) -> str:
    return (TEMPLATES_DIR / f"{name}.scad").read_text(encoding="utf8")


@pytest.mark.parametrize("path", TEMPLATE_PATHS, ids=TEMPLATE_NAMES)
def test_header_lines_present(path: Path):
    lines = [l.strip() for l in path.read_text(encoding="utf8").splitlines()[:5]]
    for prefix in REQUIRED_HEADER_PREFIXES:
        assert any(l.lower().startswith(prefix) for l in lines), f"{path.name} is missing a `{prefix}` line"


@pytest.mark.parametrize("path", TEMPLATE_PATHS, ids=TEMPLATE_NAMES)
def test_parses_without_error(path: Path):
    # Must not raise, and every parameter must have a name and a kind.
    parsed = params.parse(path.read_text(encoding="utf8"))
    for p in parsed:
        assert p.name
        assert p.kind in ("slider", "number", "choice", "bool", "text", "vector")


@needs_openscad
@pytest.mark.parametrize("path", TEMPLATE_PATHS, ids=TEMPLATE_NAMES)
def test_template_builds_ok(path: Path):
    report = check.check(path.read_text(encoding="utf8"))
    assert report.ok, report.problems
    assert report.size_mm is not None
    x, y, z = report.size_mm["x"], report.size_mm["y"], report.size_mm["z"]
    assert max(x, y, z) <= 256, f"{path.name} is larger than a 256mm bed: {report.size_mm}"


@needs_openscad
@pytest.mark.parametrize("path", TEMPLATE_PATHS, ids=TEMPLATE_NAMES)
def test_slider_extremes_still_build(path: Path):
    source = path.read_text(encoding="utf8")
    sliders = [p for p in params.parse(source) if p.kind == "slider"]
    for p in sliders:
        for extreme in (p.min, p.max):
            report = check.check(source, {p.name: extreme})
            assert report.ok, f"{path.name}: {p.name}={extreme} -> {report.problems}"


def test_mix_of_parametric_and_fixed_templates():
    parametric = [n for n in TEMPLATE_NAMES if any(not p.hidden for p in params.parse(_source(n)))]
    fixed = [n for n in TEMPLATE_NAMES if n not in parametric]
    assert len(parametric) >= 3, f"expected at least 3 templates with parameters, got {parametric}"
    assert len(fixed) >= 2, f"expected at least 2 templates with no parameters, got {fixed}"


@needs_openscad
def test_fixed_templates_report_no_parameters_hint():
    for name in TEMPLATE_NAMES:
        source = _source(name)
        visible = [p for p in params.parse(source) if not p.hidden]
        if visible:
            continue
        report = check.check(source)
        assert report.ok, report.problems
        assert any("No Customizer parameters" in h for h in report.hints), (
            f"{name}.scad has no visible parameters but check didn't report the usual hint"
        )


def test_server_lists_every_template_with_correct_has_parameters():
    listed = server._templates()
    assert set(listed) == set(TEMPLATE_NAMES)
    for name, meta in listed.items():
        visible = [p for p in params.parse(_source(name)) if not p.hidden]
        assert meta["has_parameters"] == bool(visible), name
        assert meta["parameter_count"] == len(visible), name
        assert meta["title"], f"{name} has no title"
        assert meta["description"], f"{name} has no description"
