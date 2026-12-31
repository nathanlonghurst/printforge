"""Colors survive the trip from .scad to the viewer and the exported 3MF."""

import json
import struct
from collections import Counter

import pytest
from conftest import needs_openscad

from printforge import check, colormesh, openscad

TWO = """
base = "#8E1B22"; // color
color(base) cube([40, 20, 3]);
color("#F2B822") translate([5, 5, 2.9]) cube([10, 10, 1.1]);
"""


def _open_edges(part) -> int:
    edges = Counter(frozenset((t[i], t[(i + 1) % 3])) for t in part.triangles for i in range(3))
    return sum(n % 2 for n in edges.values())


def _has_color() -> bool:
    try:
        return bool(openscad._keep_parts_flags())
    except openscad.OpenSCADNotFound:
        return False


needs_color = pytest.mark.skipif(not _has_color(), reason="this OpenSCAD writes no colors")


@needs_color
def test_check_keeps_colors():
    parts = colormesh.read(check.check(TWO).mesh_3mf)
    assert {p.color for p in parts} == {"#8E1B22", "#F2B822"}


@needs_color
def test_3mf_has_one_closed_part_per_color():
    parts = colormesh.read(colormesh.print_3mf(TWO, "Two & <colors>", {"#8E1B22": "#0044cc"}))
    assert {p.color for p in parts} == {"#0044CC", "#F2B822"}
    assert [_open_edges(p) for p in parts] == [0, 0]
    lo, hi = colormesh.bounds(parts)
    assert lo == [0, 0, 0] and hi == [40, 20, 4]


@needs_color
@pytest.mark.parametrize("paint, expected", [("", None), ('color("#8E1B22")', "#8E1B22")])
def test_cut_faces_are_not_a_second_color(paint, expected):
    source = f"difference() {{ {paint} cube(20); translate([5, 5, 5]) cube(30); }}"
    assert [p.color for p in colormesh.read(check.check(source).mesh_3mf)] == [expected]
    out = colormesh.read(colormesh.print_3mf(source, "Cut"))
    assert len(out) == 1 and _open_edges(out[0]) == 0


@needs_openscad
def test_plain_model_still_exports():
    parts = colormesh.read(colormesh.print_3mf("cube(10);", "Cube"))
    assert len(parts) == 1 and colormesh.bounds(parts)[1] == [10, 10, 10]


def test_pack_layout():
    tri = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 2.0))
    data = colormesh.pack([colormesh.Part("Ünï", "#112233", [tri]), colormesh.Part("b", None, [tri, tri])])
    size = struct.unpack("<I", data[:4])[0]
    header = json.loads(data[4 : 4 + size])
    assert size % 4 == 0 and len(data) == 4 + size + 3 * 36
    assert header["parts"][0] == {"name": "Ünï", "color": "#112233", "triangles": 1, "item": ""}
    assert struct.unpack("<9f", data[4 + size : 4 + size + 36])[-1] == 2.0


def test_recolor_and_stl():
    tri = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 2.0))
    parts = colormesh.recolor([colormesh.Part("a", None, [tri]), colormesh.Part("b", "#112233", [tri])], {"": "#abcdef", "#112233": "junk"})
    assert [p.color for p in parts] == ["#ABCDEF", "#112233"]
    from printforge import stl

    assert stl.measure(colormesh.to_stl(parts)).facets == 2
