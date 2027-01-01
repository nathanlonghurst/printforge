"""Fonts, text running off its part, and undersides that need support."""

import re

import pytest
from conftest import needs_openscad

from printforge import check, lettering

pytestmark = needs_openscad


def support(source):
    return [h for h in check.check(source).hints if h.startswith("Needs support")]


def off(source):
    return [h for h in check.check(source).hints if "runs off" in h]


@pytest.fixture
def knows_fonts():
    try:
        lettering._resolve("")
    except LookupError:
        pytest.skip("this OpenSCAD can't say which font it used")


def test_a_missing_font_is_a_problem(knows_fonts):
    model = 'f = "{}";\nmodule t() linear_extrude(2) text("Hi", font = f);\nt();'
    report = check.check(model.format("Nope Sans:style=Bold"))
    assert not report.ok and "Nope Sans" in report.problems[0]
    for font in ("", "Liberation Sans", "liberation sans:style=Bold", "Liberation Sans:bold", "sans-serif"):
        report = check.check(model.format(font))
        assert report.ok and not any("style" in h for h in report.hints), font
    report = check.check(model.format("Liberation Sans:style=Wobbly"))
    assert report.ok and any('no style "Wobbly"' in h for h in report.hints)


def test_text_off_its_plate():
    plate = "cube([{}, 20, 3]);\n"
    raised = 'translate([2, 5, 2.8]) linear_extrude(1.2) text("WORKSHOP");'
    assert off(plate.format(90) + raised) == []
    (hint,) = off(plate.format(40) + raised)
    assert '"WORKSHOP"' in hint and "x 40 to" in hint
    cut = 'difference() {{ cube([{}, 20, 3]); translate([2, 5, 2]) linear_extrude(5) text("WORKSHOP"); }}'
    assert off(cut.format(90)) == [] and len(off(cut.format(40))) == 1


def test_text_on_a_wall_or_with_its_own_backing_is_fine():
    wall = 'cube([90, 3, 20]); translate([2, 0.2, 5]) rotate([90, 0, 0]) linear_extrude(1) text("WORKSHOP");'
    assert off(wall) == []
    assert off('linear_extrude(2) offset(r = 3) text("Ada"); linear_extrude(4) text("Ada");') == []
    assert off('linear_extrude(4) text("Ada");') == []
    assert off('cube([60, 20, 3]); translate([5, 10, 2]) rotate([90, 0, 0]) linear_extrude(3) text("Ada");') == []


def test_undersides_that_need_support():
    post = "cube([10, 20, 30]);"
    (shelf,) = support(post + "translate([0, 0, 26]) cube([50, 20, 4]);")
    assert "z = 26.0" in shelf and re.search(r"sticks out about (3[7-9]|40) mm", shelf)
    (bridge,) = support("difference() { cube([60, 20, 30]); translate([10, -1, -1]) cube([40, 22, 21]); }")
    assert "bridge of about 40 mm" in bridge
    (slot,) = support("difference() { cube([80, 20, 60]); translate([4, -1, 10]) cube([72, 5, 40]); }")
    assert re.search(r"sticks out about [34] mm", slot), "a wide shallow slot hangs from its back wall"
    assert "mid-air" in support(post + "translate([30, 0, 10]) cube(8);")[0]


@pytest.mark.parametrize("fine", [
    "cube(20);",
    "difference() { cube([30, 20, 30]); translate([11, -1, 5]) cube([8, 22, 12]); }",  # short bridge
    "cylinder(d1 = 10, d2 = 40, h = 15);",  # exactly 45 degrees
    "difference() { cube([20, 20, 20]); translate([10, -1, 10]) rotate([-90, 0, 0]) cylinder(d = 8, h = 22, $fn = 48); }",
    "cube([10, 20, 30]); translate([0, 0, 26]) cube([11.5, 20, 4]);",  # a small lip
    "difference() { cylinder(d = 40, h = 30); translate([0, 0, 3]) cylinder(d = 34, h = 30); }",
])
def test_undersides_that_print_fine(fine):
    assert support(fine) == []


def test_the_page_skips_the_review():
    assert check.check("cube(5); translate([30, 0, 10]) cube(8);", review=False).hints == [
        h for h in check.check("cube(5); translate([30, 0, 10]) cube(8);").hints if not h.startswith("Needs support")
    ]


def test_letters_are_found_in_both_openscad_dialects():
    tree = """linear_extrude(height = 2, center = false, convexity = 1{}, $fn = 0, $fa = 12, $fs = 2) {{
\ttext(text = "Hi", size = 10, font = "", $fn = 0);
}}"""
    placed = lambda extra: lettering.find(tree.format(extra))[0].outer is not None  # noqa: E731
    assert placed("") and placed(", scale = [1, 1]") and placed(", twist = 0, scale = 1")
    assert not any(map(placed, (", scale = [1.5, 1]", ", scale = 1.2", ", scale = 0.5", ", twist = 30", ", twist = 0.5")))
