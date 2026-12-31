"""The two boxes become one MakerWorld-style file, and come apart again."""

import pytest
from conftest import needs_openscad

from printforge import check, params, sections

PARAMS = """/* [Size] */
// Width (mm)
width = 20; // [10:60]

/* [Color] */
// Paint
paint = "#C12E1F"; // color"""
CODE = """wall = 2;

module body() {
  color(paint) cube([width, 10, wall]);
}

body();"""


@needs_openscad
def test_layout_builds_and_round_trips():
    source, problems = sections.assemble("Tray", CODE, PARAMS, "A tray", "tray, desk")
    assert problems == []
    order = [source.index(s) for s in ("// title: Tray", "[Size]", "[Color]", "[Hidden]", "$fn = 64;", "wall = 2;", "module body")]
    assert order == sorted(order)
    assert [(p.name, p.hidden) for p in params.parse(source)] == [("width", False), ("paint", False), ("wall", True)]
    assert check.check(source, {"width": 30}).size_mm == {"x": 30.0, "y": 10.0, "z": 2.0}

    parts = sections.split(source)
    assert parts["parameters"] == PARAMS and parts["title"] == "Tray" and parts["tags"] == "tray, desk"
    again, problems = sections.assemble(parts["title"], parts["code"], parts["parameters"], parts["description"], parts["tags"])
    assert problems == [] and again == source


@needs_openscad
def test_fixed_model_shows_no_sliders():
    source, problems = sections.assemble("Cube", "side = 10;\n$fn = 32;\ncube(side);")
    assert problems == [] and source.count("$fn") == 1 and "description" not in source
    report = check.check(source)
    assert report.ok and report.parameters == []


@pytest.mark.parametrize("parameters, code, expected", [
    ("width = 20;\ncube(width);", "cube(width);", "is not a parameter"),
    ("width = 20;\nhalf = width / 2;", "cube([width, half, 1]);", "is not a parameter"),
    ("module a() { cube(1); }", "a();", "is not a parameter"),
    ("/* [Hidden] */\nx = 1;", "cube(x);", "leave out [Hidden]"),
    ("width = 20;\ndepth = 5;", "cube(width); // depth", "do nothing: depth"),
    ("// just a note", "cube(1);", "no `name = value;`"),
    ("", "  ", "`code` is empty"),
])
def test_wrong_box_is_explained(parameters, code, expected):
    source, problems = sections.assemble("T", code, parameters)
    assert source == "" and expected in " ".join(problems)


def test_split_keeps_every_line_of_a_file_it_did_not_write():
    source = "// Hook\nwidth = 5; // [1:9]\nhalf = width / 2;\ndepth = 3; // [1:9]\ncube([width, half, depth]);"
    parts = sections.split(source)
    assert parts["parameters"].endswith("width = 5; // [1:9]")
    assert parts["code"].startswith("half = width / 2;\ndepth = 3;")


def test_code_with_backslashes_and_braces_survives():
    source, _ = sections.assemble("T", 'echo("a\\\\1 {{title}}");\ncube(1);')
    assert 'echo("a\\\\1 {{title}}");' in source
