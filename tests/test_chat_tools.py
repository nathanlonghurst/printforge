"""check_fit, edit_model, organize_prints and arrange_prints."""

import json

import pytest
from conftest import has_openscad, needs_openscad
from mcp.server.mcpserver.exceptions import ToolError

from printforge import fit, library, openscad, server, workspace
from test_viewer import _env  # noqa: F401 - isolates the home folder

needs_fast = pytest.mark.skipif(not has_openscad() or not openscad.fast_flags(), reason="this OpenSCAD is too slow for round parts")

BOX = "// title: Box\ndifference() { cube([40, 30, 20]); translate([5, 5, 5]) cube([20.4, 10.4, 20]); }"
PLUG = "// title: Plug\nwidth = 20; // [10:30]\ncube([width, 10, 15]);"


@pytest.fixture
def box_and_plug():
    workspace.save_model("Box", BOX)
    workspace.save_model("Plug", PLUG)


def read(result):
    return json.loads(result[0])


@needs_openscad
async def test_fit_measures_the_gap(box_and_plug):
    (row,) = read(await server.check_fit("Box", "Plug", offset=[5.1, 5.2, 5]))["pairs"]
    assert row["result"] == "touch"
    room = row["second_can_move_mm"]
    for way, gap in {"-x": 0.1, "+x": 0.3, "-y": 0.2, "+y": 0.2, "-z": 0}.items():
        assert room[way] == pytest.approx(gap, abs=0.02), way
    assert room["+z"] == "more than 5"
    assert row["gap_per_side_when_centered_mm"]["x"] == pytest.approx(0.2, abs=0.02)


@needs_openscad
async def test_fit_finds_a_collision(box_and_plug):
    result = await server.check_fit("Box", "Plug", at=[15.2, 10.2, 5], values={"width": 22})
    (row,) = read(result)["pairs"]
    assert row["result"] == "collide" and [o["size"] for o in row["overlaps"]] == [[0.8, 10, 15]] * 2
    assert row["overlap_mm3"] == pytest.approx(1.6 * 10 * 15, rel=0.01)
    assert len(result) == 2, "one picture"
    (row,) = read(await server.check_fit("Box", "Plug", offset=[100, 0, 0], views=[]))["pairs"]
    assert row["result"] == "apart" and row["between_boxes_mm"] == {"x": 60.0}


@needs_fast
async def test_resting_on_a_face_does_not_block_sliding():
    workspace.save_model("Post", "cube([60, 60, 4], center = true); translate([0, 0, 2]) cylinder(d = 20, h = 30, $fn = 64);")
    workspace.save_model("Ring", "difference() { cylinder(d = 30, h = 20, $fn = 64); translate([0, 0, -1]) cylinder(d = 21, h = 22, $fn = 64); }")
    (row,) = read(await server.check_fit("Post", "Ring", offset=[0, 0, 2], views=[]))["pairs"]
    assert row["result"] == "touch" and row["second_can_move_mm"]["-z"] == 0
    assert row["gap_per_side_when_centered_mm"] == pytest.approx({"x": 0.5, "y": 0.5}, abs=0.03)


@needs_openscad
async def test_a_slow_openscad_still_says_if_parts_collide(box_and_plug, monkeypatch):
    def too_slow(*_):
        raise openscad.BuildError("too slow", timed_out=True)

    monkeypatch.setattr(fit, "_gaps", too_slow)
    (row,) = read(await server.check_fit("Box", "Plug", offset=[5.1, 5.2, 5], views=[]))["pairs"]
    assert row["result"] == "no collision" and "gaps_not_measured" in row


async def test_fit_needs_two_prints_or_a_space(box_and_plug):
    for args in ({}, {"first": "Box"}, {"first": "Box", "second": "Plug", "space": "Box"}, {"space": "Box"}, {"first": "Box", "second": "Ghost"}):
        with pytest.raises(ToolError):
            await server.check_fit(**args)


@needs_openscad
async def test_edit_changes_only_what_was_asked(box_and_plug):
    data = read(await server.edit_model("Plug", [{"old": "width = 20;", "new": "width = 24;"}, {"old": "10, 15]", "new": "10, 18]"}]))
    assert data["ok"] and data["size_mm"] == {"x": 24.0, "y": 10.0, "z": 18.0} and data["saved_as"]["version"] == 2
    before = workspace.load_source("plug")
    for old in ("height", "", "width"):  # missing, empty, more than once
        with pytest.raises(ToolError, match="Edit 1"):
            await server.edit_model("Plug", [{"old": old, "new": "x"}])
    assert not read(await server.edit_model("Plug", [{"old": "cube(", "new": "cub("}]))["ok"]
    assert workspace.load_source("plug") == before


def test_sorting_makes_folders(box_and_plug):
    out = server.organize_prints([{"print": "Box", "folder": "Home/Desk"}, {"print": "Plug", "folder": "Home"}])
    assert out["folders"]["Home/Desk"] == ["Box"] and out["folders"]["Home"] == ["Plug"]
    assert (workspace.home() / "Home" / "Desk" / "box").is_dir()
    assert server.organize_prints([{"print": "Box", "folder": ""}])["folders"]["(top)"] == ["Box"]
    with pytest.raises(ToolError):
        server.organize_prints([{"print": "Plug", "folder": "Other"}, {"print": "Ghost", "folder": "Other"}])
    assert "Other" not in library.folders(), "a wrong name stops everything"
    for bad in ("../out", ".trash", "Home/../..", "box"):
        with pytest.raises(ToolError):
            server.organize_prints([{"print": "Plug", "folder": bad}])


@needs_openscad
async def test_arranging_a_space(box_and_plug):
    result = await server.arrange_prints("Set", [
        {"print": "Box"}, {"print": "Plug", "on": "Box"}, {"print": "Plug", "turn": [0, 90, 0]},
        {"print": "Plug", "at": [0, 0, 0]},
    ])
    data = read(result)
    first, top, beside, _ = data["prints"]
    assert first["min"] == [-20, -15, 0] and top["min"] == [-10, -5, 20]
    assert beside["min"][0] == 30 and beside["max"][2] == 20 and beside["min"][2] == 0
    assert [(c["first"], c["second"]) for c in data["collisions"]] == [("Box", "Plug #3")]
    assert len(result) == 2 and len(workspace.load_meta("set")["space"]) == 4
    pairs = read(await server.check_fit(space="Set"))["pairs"]
    assert {p["result"] for p in pairs} >= {"collide", "touch"}

    assert read(await server.arrange_prints("Set", [{"print": "Plug"}]))["saved_as"]["version"] == 2
    for name, prints in (("Box", [{"print": "Plug"}]), ("New", []), ("New", [{"print": "Set"}]), ("New", [{"print": "Ghost"}]),
                         ("New", [{"print": "Plug", "on": "Box"}]), ("New", [{"print": "Plug", "at": [1, 2]}]),
                         ("New", [{"print": "Plug", "at": [0, 0, 0], "offset": [0, 0, 0]}])):
        with pytest.raises(ToolError):
            await server.arrange_prints(name, prints)
    with pytest.raises(ToolError, match="space"):
        await server.edit_model("Set", [{"old": "a", "new": "b"}])
