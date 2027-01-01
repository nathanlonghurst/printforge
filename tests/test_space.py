"""Several prints in one space become one OpenSCAD file."""

import json

import pytest
from conftest import needs_openscad

from printforge import check, colormesh, importer, library, params, server, space, viewer, workspace
from test_colormesh import needs_color
from test_viewer import _env, _get, _post  # noqa: F401 - isolates the home folder

TRAY = """// title: Tray
/* [Size] */
// Width (mm)
width = 20; // [10:60]
/* [Hidden] */
$fn = 8;
wall = width / 10;
module body() { color("#FF0000") cube([width, 10, wall]); }
body();"""
PEG = """width = 4; // [2:9]
function twice(x) = x * 2;
module body() { cylinder(d = width, h = twice(5), $fn = 6); }
body(); // no newline after this"""


def at(slug, **kw):
    return {"slug": slug, **kw}


@pytest.fixture
def two():
    return workspace.save_model("Tray", TRAY), workspace.save_model("3 peg", PEG)


@needs_openscad
def test_same_names_do_not_clash_and_sliders_survive(two):
    tray, peg = two
    objects = space.clean([at(tray, values={"width": 30}), at(peg, x=5, y=5, z=3), at(peg, x=25, y=5, z=3)])
    source = space.compose("Desk set", objects)
    report = check.check(source)
    assert report.ok, report.problems
    assert report.size_mm["x"] == 30 and report.size_mm["z"] == 13 and report.pieces == 1
    names = {p.name: p.group for p in params.parse(source) if not p.hidden}
    assert names == {"tray_width": "Tray: Size", "n3_peg_width": "3 peg"}
    assert source.count("module part_n3_peg(") == 1  # used twice, written once
    assert check.check(source, {"tray_width": 40}).size_mm["x"] == 40


@needs_openscad
def test_different_settings_of_one_print_stay_apart(two):
    objects = space.clean([at(two[0]), at(two[0], values={"width": 50}, y=20)])
    source = space.compose("Two", objects)
    assert {p.name for p in params.parse(source) if not p.hidden} == {"tray_width", "tray2_width"}
    assert check.check(source).size_mm["x"] == 50


@needs_openscad
def test_openscad_and_the_mesh_agree_on_turns(two):
    objects = space.clean([at(two[0], x=7, y=-3, z=2, rx=30, ry=-40, rz=110)])
    lo, hi = colormesh.bounds(colormesh.read(colormesh.print_3mf(space.compose("T", objects), "T")))
    lo2, hi2 = colormesh.bounds(space.mesh_parts(objects))
    assert lo == pytest.approx(lo2, abs=0.01) and hi == pytest.approx(hi2, abs=0.01)


@needs_color
def test_picked_colors(two):
    objects = space.clean([at(two[0], colors={"#FF0000": "#0044CC"}), at(two[1], x=60, colors={"": "#00AE42"})])
    data, note = space.export("C", objects, "3mf")
    assert note == "" and {p.color for p in colormesh.read(data)} == {"#0044CC", "#00AE42"}


def _cube_import(tmp_path):
    p = [(10.0 * (i & 1), 10.0 * (i >> 1 & 1), 10.0 * (i >> 2 & 1)) for i in range(8)]
    quads = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    file = tmp_path / "cube.stl"
    file.write_bytes(colormesh.to_stl([colormesh.Part("", None, [t for a, b, c, d in quads for t in ((p[a], p[b], p[c]), (p[a], p[c], p[d]))])]))
    return importer.run(str(file), pictures=False)[0]["library_name"]


@needs_openscad
def test_an_imported_mesh_joins_in_openscad(two, tmp_path, monkeypatch):
    objects = space.clean([at(two[0], z=9), at(_cube_import(tmp_path), x=2)])
    report = check.check(space.compose("Mix", objects))
    assert report.ok and report.pieces == 1 and report.size_mm == {"x": 20.0, "y": 10.0, "z": 11.0}
    monkeypatch.setattr(space, "MAX_MESH_TRIANGLES", 5)
    with pytest.raises(space.SpaceError, match="too many"):
        space.export("Mix", objects, "scad")
    data, note = space.export("Mix", objects, "stl")
    assert note and len(data) > 84


@needs_openscad
def test_save_open_again_and_guard_names(two):
    objects = space.clean([at(two[0]), at(two[1], z=1)])
    slug = space.save("Desk set", objects)
    assert workspace.load_meta(slug)["space"] == [{**o, "slug": f"desk-set.{o['slug']}"} for o in objects]
    assert len(library.entries()[0]["files"]) == 3
    assert space.save("Desk set", objects, replacing=slug) == slug
    for name, replacing in (("Desk set", ""), ("Tray", ""), ("Tray", "tray")):
        with pytest.raises(space.SpaceError):
            space.save(name, objects, replacing)
    workspace.save_model("Desk set", "cube(1);")  # the AI rewrote it: the old layout is no longer true
    assert "space" not in workspace.load_meta(slug)


@pytest.mark.parametrize("bad", [None, [], [{}], ["x"], [{"slug": "ghost"}], [{"slug": "tray", "x": "far"}], [{"slug": "tray", "x": float("inf")}]])
def test_bad_input_is_explained(two, bad):
    with pytest.raises(space.SpaceError):
        space.clean(bad)


@needs_openscad
def test_the_page_saves_and_exports_a_space(two):
    base, token = viewer.ensure_running(), viewer._token
    body = {"name": "Desk set", "objects": [at(two[0]), at(two[1], x=30)]}
    status, data, _ = _post(f"{base}/api/space/export", {**body, "format": "scad"}, token=token)
    assert status == 200 and check.check(data.decode()).size_mm["x"] == 32.0
    status, data, _ = _post(f"{base}/api/space/save", body, token=token)
    assert status == 200 and json.loads(data)["slug"] == "desk-set"
    assert len(json.loads(_get(f"{base}/api/m/desk-set", token=token)[1])["space"]) == 2
    assert _post(f"{base}/api/m/desk-set/render", {}, token=token)[0] == 200
    looked_up = json.loads(server.find_prints(name="Desk set")[0])
    assert looked_up["kind"] == "space" and "code" not in looked_up

    assert _post(f"{base}/api/space/save", body, token=token)[0] == 422  # the name is taken
    assert _post(f"{base}/api/space/export", {**body, "format": "exe"}, token=token)[0] == 404
    assert _post(f"{base}/api/space/export", {"objects": [], "format": "stl"}, token=token)[0] == 422
    assert _post(f"{base}/api/space/save", body, token="wrong")[0] == 403


def _code(slug):
    return workspace.load_source(slug)


@needs_openscad
async def test_a_space_has_its_own_copies(two):
    slug = space.save("Desk set", space.clean([at(two[0]), at(two[1], x=60)]))
    peg, copy = two[1], f"desk-set.{two[1]}"
    before = _code(peg)
    workspace.save_model(workspace.load_meta(peg)["name"], "cube(3);")
    assert _code(copy) == before, "changing the original leaves the space alone"
    original = _code(peg)
    data = json.loads((await server.check_model(copy, "cube([7, 7, 7]);"))[0])
    assert data["ok"], data
    assert "7, 7" in _code(copy) and _code(peg) == original, "and the other way round"
    assert "7, 7" in _code(slug), "the space's own file follows"
    assert {i["slug"] for i in library.entries()} == {*two, slug}, "copies are not listed as prints"

    assert space.add_copy(slug, copy) == copy
    fresh = space.add_copy(slug, peg)  # adding the original again brings in the original
    assert fresh == f"{copy}-2" and _code(fresh) == original and space.add_copy(slug, peg) == fresh
    assert library.trash(copy) is None and library.exists(copy)
    library.trash(peg)
    assert check.check(_code(slug)).ok and _code(copy), "the space works without the original"


@needs_openscad
def test_spaces_from_before_get_copies_when_opened(two):
    workspace.save_model("Old", "cube(1);", space=space.clean([at(two[0])]))
    base, token = viewer.ensure_running(), viewer._token
    got = json.loads(_get(f"{base}/api/m/old", token=token)[1])
    assert got["space"][0]["slug"] == f"old.{two[0]}" and library.exists(f"old.{two[0]}")


@needs_openscad
def test_new_spaces_are_real_and_can_be_renamed(two):
    base, token = viewer.ensure_running(), viewer._token
    call = lambda action, **body: json.loads(_post(f"{base}/api/space/{action}", body, token=token)[1])  # noqa: E731
    library.create_folder("Gifts")
    first, second = call("new", name="Space", folder="Gifts"), call("new", name="Space")
    assert (first["name"], second["name"], first["objects"]) == ("Space", "Space 2", [])
    assert {(i["slug"], i["kind"], i["folder"]) for i in library.entries()} >= {("space", "space", "Gifts"), ("space-2", "space", "")}
    copy = call("add", space="space", slug=two[0])["slug"]
    assert call("save", name="Space", replacing="space", objects=[at(copy)])["objects"][0]["slug"] == copy
    new = call("rename", space="space", name="Desk: set")
    assert new["slug"] == "desk-set" and new["objects"][0]["slug"] == f"desk-set.{two[0]}"
    assert workspace.load_meta(new["objects"][0]["slug"])["slug"] == new["objects"][0]["slug"]
    assert sorted(p.name for p in (workspace.locate("desk-set") / "exports").iterdir()) == ["desk-set.3mf", "desk-set.scad", "desk-set.stl"]
    assert library.folder_of(workspace.locate("desk-set")) == "Gifts" and not library.exists("space")
    assert "already" in call("rename", space="desk-set", name="Space 2")["error"]
    assert not call("rename", space=two[0], name="Nope")["ok"] and not call("add", space=two[0], slug=two[1])["ok"]
    assert call("save", name="Desk: set", replacing="desk-set", objects=[])["objects"] == [], "emptied again"
