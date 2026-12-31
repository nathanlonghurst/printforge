"""import_file: measuring files other people made, and refusing bad ones.
Every fixture is made here, in code."""

import io
import json
import struct
import zipfile
import zlib

import pytest
from conftest import needs_openscad
from mcp import Client

from printforge import importer, rules, server, slicing, workspace

CORE = 'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"'
PROD = 'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"'
MATERIAL = 'xmlns:m="http://schemas.microsoft.com/3dmanufacturing/material/2015/02"'
QUADS = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]


def box(lo, hi, inward=False):
    """12 triangles, facing out (or in, for a cavity)."""
    p = [(x, y, z) for z in (lo[2], hi[2]) for y in (lo[1], hi[1]) for x in (lo[0], hi[0])]
    tris = [t for a, b, c, d in QUADS for t in ((p[a], p[b], p[c]), (p[a], p[c], p[d]))]
    return [t[::-1] for t in tris] if inward else tris


def slotted(tilt=0.0):
    """A 40 x 20 x 30 block. Its front (y = 0) has a slot 24 wide (x 8 to 32),
    16 high (z 6 to 22) and 3 deep. tilt shears y by x, like a turned part."""
    out = [t for t in box((0, 0, 0), (40, 20, 30)) if not all(p[1] == 0 for p in t)]
    out += [t for t in box((8, 0, 6), (32, 3, 22), inward=True) if not all(p[1] == 0 for p in t)]
    outer, inner = [(0, 0), (40, 0), (40, 30), (0, 30)], [(8, 6), (32, 6), (32, 22), (8, 22)]
    for i in range(4):
        j = (i + 1) % 4
        a, b, c, d = ((x, 0, z) for x, z in (outer[i], outer[j], inner[j], inner[i]))
        out += [(a, b, c), (a, c, d)]
    return [tuple((x, y + tilt * x, z) for x, y, z in t) for t in out]


def binary_stl(tris):
    return bytes(80) + struct.pack("<I", len(tris)) + b"".join(struct.pack("<12fH", 0, 0, 0, *a, *b, *c, 0) for a, b, c in tris)


def mesh_xml(tris, extra=lambda i: ""):
    verts = list(dict.fromkeys(p for t in tris for p in t))
    index = {p: i for i, p in enumerate(verts)}
    return (
        "<mesh><vertices>" + "".join('<vertex x="%r" y="%r" z="%r"/>' % p for p in verts) + "</vertices><triangles>"
        + "".join('<triangle v1="%d" v2="%d" v3="%d"%s/>' % (*(index[p] for p in t), extra(i)) for i, t in enumerate(tris))
        + "</triangles></mesh>"
    )


def model(resources, build="", unit="millimeter"):
    return f'<?xml version="1.0"?><model unit="{unit}" {CORE} {PROD} {MATERIAL}><resources>{resources}</resources><build>{build}</build></model>'


def zipped(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)
    return out.getvalue()


def three_mf(resources, build='<item objectid="1"/>', unit="millimeter", **more):
    return zipped({"3D/3dmodel.model": model(resources, build, unit), **more})


CUBE = f'<object id="1">{mesh_xml(box((0, 0, 0), (10, 20, 30)))}</object>'


@pytest.fixture
def save(tmp_path):
    def write(name, data):
        path = tmp_path / name
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
        return str(path)

    return write


def measure(path, **kw):
    return importer.run(path, pictures=False, **kw)[0]


# --- slices ---------------------------------------------------------------


@pytest.mark.parametrize("tilt", [0.0, 0.003])
def test_slot_size_and_depth(save, tilt):
    path = save("block.stl", binary_stl(slotted(tilt)))
    out = measure(path, slices=[{"axis": "y", "at": 1.5}, {"axis": "z", "at": 10}])
    edge, hole = out["slices"][0]["outlines"]
    assert edge["kind"] == "outer edge" and hole["kind"] == "hole"
    assert hole["shape"] == "rectangle"
    assert hole["size"] == {"x": pytest.approx(24, abs=0.05), "z": pytest.approx(16, abs=0.05)}
    assert hole["min"] == {"x": pytest.approx(8, abs=0.05), "z": pytest.approx(6, abs=0.05)}
    assert hole["pocket"]["type"] == "pocket"
    assert hole["pocket"]["depth"] == pytest.approx(3, abs=0.05)
    assert hole["pocket"]["opens_at"]["y"] == pytest.approx(20 * tilt, abs=0.05)
    # Cut the other way, the slot is a notch, and its corners are listed.
    notch = out["slices"][1]["outlines"][0]
    assert notch["shape"] == "8 corners" and any(c == pytest.approx([8, 3 + 8 * tilt], abs=0.02) for c in notch["corners"])


def test_through_hole_closed_cavity_and_empty_slice():
    hollow = box((0, 0, 0), (20, 20, 20)) + box((5, 5, 5), (15, 15, 12), inward=True)
    cut = slicing.cut([("", hollow)], ((0, 0, 0), (20, 20, 20)), "z", 8)
    pocket = cut["outlines"][1]["pocket"]
    assert pocket["type"] == "closed inside" and pocket["depth"] == 7
    tube = [t for t in hollow if not all(p[2] in (5, 12) for p in t) or len({p[2] for p in t}) > 1]
    tube = [tuple((x, y, {5: 0, 12: 20}.get(z, z)) for x, y, z in t) for t in tube]
    ends = [t for t in tube if len({p[2] for p in t}) == 1]
    ring = [t for t in tube if t not in ends]
    for z in (0, 20):
        o, i = [(0, 0), (20, 0), (20, 20), (0, 20)], [(5, 5), (15, 5), (15, 15), (5, 15)]
        for a in range(4):
            b = (a + 1) % 4
            ring += [((*o[a], z), (*o[b], z), (*i[b], z)), ((*o[a], z), (*i[b], z), (*i[a], z))]
    through = slicing.cut([("", ring)], ((0, 0, 0), (20, 20, 20)), "z", 8)["outlines"][1]["pocket"]
    assert through["type"] == "goes through" and through["depth"] == 20
    assert "Nothing here" in slicing.cut([("", hollow)], ((0, 0, 0), (20, 20, 20)), "z", 50)["note"]


def test_gaps_in_the_mesh_are_reported():
    tris = box((0, 0, 0), (10, 10, 10))[:-1]
    assert "didn't close" in slicing.cut([("", tris)], ((0, 0, 0), (10, 10, 10)), "z", 5)["note"]


# --- 3MF ------------------------------------------------------------------


def nested_3mf():
    """Root -> object 5 -> [object 3 in b.model -> mesh 7 in c.model, mesh 8 there]."""
    turn = "1 0 0 0 0 1 0 -1 0"  # stands y up as z
    return zipped({
        "3D/3dmodel.model": model(
            '<object id="5"><components>'
            '<component p:path="/3D/b.model" objectid="3" transform="1 0 0 0 1 0 0 0 1 100 0 0"/>'
            '<component p:path="/3D/c.model" objectid="8"/></components></object>',
            f'<item objectid="5" transform="{turn} 0 0 50"/><item objectid="5" printable="0"/>',
        ),
        "3D/b.model": model('<object id="3"><components><component p:path="/3D/c.model" objectid="7" transform="2 0 0 0 1 0 0 0 1 0 5 0"/></components></object>'),
        "3D/c.model": model(
            f'<object id="7">{mesh_xml(box((0, 0, 0), (1, 2, 3)))}</object><object id="8">{mesh_xml(box((0, 0, 0), (4, 4, 4)))}</object>', unit="centimeter"
        ),
        "Metadata/model_settings.config": '<config><object id="5"><metadata key="name" value="Lamp"/><metadata key="extruder" value="2"/>'
        '<part id="3" subtype="normal_part"><metadata key="name" value="Shade"/></part>'
        '<part id="8" subtype="normal_part"><metadata key="name" value="Foot"/><metadata key="extruder" value="1"/></part></object></config>',
        "Metadata/project_settings.config": '{"filament_colour": ["#ff0000", "#00FF00FF"]}',
    })


def test_nested_parts_units_names_and_colors(save):
    out = measure(save("lamp.3mf", nested_3mf()))
    first, second = out["items"]
    assert (first["id"], second["id"], first["name"]) == ("5", "5#2", "Lamp")
    assert second["printable"] is False
    shade, foot = first["parts"]
    assert (shade["id"], shade["name"], shade["color"]) == ("5/3/7", "Shade", "#00FF00")
    assert (foot["id"], foot["name"], foot["color"]) == ("5/8", "Foot", "#FF0000")
    # c.model is in cm: 1x2x3 cm, stretched x2 in x, moved 5 in y then 100 in x.
    assert shade["size"] == [20, 20, 30] and shade["min"] == [100, 5, 0]
    assert shade["size_before_placing"] == [10, 20, 30]
    assert first["size"] == [120, 40, 40]
    # On the plate: y becomes z, z becomes -y, then up 50.
    assert first["on_plate"] == {"min": [0, -40, 50], "max": [120, 0, 90]}


def test_load_parts_for_the_viewer(save):
    slug = measure(save("lamp.3mf", nested_3mf()))["library_name"]
    parts = importer.load_parts(slug)
    assert [(p.name, p.color, p.item, len(p.triangles)) for p in parts[:2]] == [
        ("Lamp: Shade", "#00FF00", "Lamp (5)", 12),
        ("Lamp: Foot", "#FF0000", "Lamp (5)", 12),
    ]
    assert min(p[2] for t in parts[0].triangles for p in t) == 55  # placed on the plate
    workspace.save_model("Mine", "cube(1);")
    with pytest.raises(importer.ImportFileError):
        importer.load_parts("mine")


def test_standard_material_colors_and_modifier_parts(save):
    red_blue = mesh_xml(box((0, 0, 0), (1, 1, 1)), lambda i: ' pid="9" p1="1"' if i < 4 else "")
    data = three_mf(
        '<basematerials id="8"><base name="A" displaycolor="#112233FF"/></basematerials>'
        '<m:colorgroup id="9"><m:color color="#FF0000"/><m:color color="#0000FF"/></m:colorgroup>'
        f'<object id="1" pid="8" pindex="0" name="Mixed">{red_blue}</object>'
        f'<object id="2">{mesh_xml(box((0, 0, 0), (50, 50, 50)))}</object>'
        '<object id="3"><components><component objectid="1"/><component objectid="2"/></components></object>',
        '<item objectid="3"/>',
        **{"Metadata/model_settings.config": '<config><object id="3"><part id="2" subtype="negative_part"/></object></config>'},
    )
    out = measure(save("m.3mf", data))
    item = out["items"][0]
    assert item["parts"][0]["color"] == ["#112233", "#0000FF"]
    assert item["parts"][1]["role"] == "negative_part"
    assert item["size"] == [1, 1, 1]  # the negative part isn't plastic
    assert {p.color: len(p.triangles) for p in importer.load_parts(out["library_name"])} == {"#112233": 8, "#0000FF": 4}


def test_picking_a_part(save):
    path = save("lamp.3mf", nested_3mf())
    with pytest.raises(importer.ImportFileError, match="several items"):
        measure(path, slices=[{"axis": "z", "at": 1}])
    with pytest.raises(importer.ImportFileError, match="Use an id"):
        measure(path, part="Shade")  # two items have one
    out = measure(path, part="5/3", slices=[{"axis": "z", "at": 1}])
    assert len(out["items"]) == 1 and out["slices"][0]["outlines"][0]["size"] == {"x": 20, "y": 20}


# --- bad files ------------------------------------------------------------

BOMB = '<?xml version="1.0"?><!DOCTYPE m [<!ENTITY a "ha"><!ENTITY b "&a;&a;&a;">]><model>&b;</model>'
DOUBLING = CUBE + "".join(
    f'<object id="{i}"><components><component objectid="{i - 1}"/><component objectid="{i - 1}"/></components></object>' for i in range(2, 30)
)
BAD = {
    "not a zip": (b"hello", "not a working 3MF"),
    "cut short": (three_mf(CUBE)[:200], "not a working 3MF"),
    "no model": (zipped({"a.txt": "hi"}), "no 3D model"),
    "entities": (zipped({"3D/3dmodel.model": BOMB}), "DOCTYPE"),
    "broken xml": (zipped({"3D/3dmodel.model": "<model><resources>"}), "not valid"),
    "cycle": (three_mf('<object id="1"><components><component objectid="1"/></components></object>'), "contains itself"),
    "doubling": (three_mf(DOUBLING, '<item objectid="29"/>'), "too many"),
    "missing object": (three_mf(CUBE, '<item objectid="77"/>'), "missing"),
    "missing file": (three_mf('<object id="1"><components><component p:path="/x.model" objectid="1"/></components></object>'), "missing"),
    "bad index": (three_mf(CUBE.replace('v1="0"', 'v1="99"', 1)), "doesn't exist"),
    "negative index": (three_mf(CUBE.replace('v1="0"', 'v1="-1"', 1)), "not valid"),
    "nan": (three_mf(CUBE.replace('x="0"', 'x="nan"', 1)), "not a real number"),
    "short transform": (three_mf(CUBE, '<item objectid="1" transform="1 0 0"/>'), "12 numbers"),
    "unknown unit": (three_mf(CUBE, unit="cubit"), "unknown unit"),
    "empty plate": (three_mf(CUBE, ""), "no shape"),
}


@pytest.mark.parametrize("case", BAD)
async def test_bad_3mf_is_a_clear_tool_error(save, case):
    data, words = BAD[case]
    async with Client(server.mcp) as client:
        result = await client.call_tool("import_file", {"path": save("bad.3mf", data), "views": []})
    assert result.is_error and words in result.content[0].text
    assert "Traceback" not in result.content[0].text
    assert workspace.list_models() == []  # nothing kept


def test_limits(save, monkeypatch):
    monkeypatch.setattr(importer, "MAX_XML_BYTES", 1000)
    with pytest.raises(importer.ImportFileError, match="unpacks to far more"):
        measure(save("a.3mf", three_mf(CUBE)))
    monkeypatch.undo()
    monkeypatch.setattr(importer, "MAX_TRIANGLES", 5)
    for name, data in (("b.3mf", three_mf(CUBE)), ("b.stl", binary_stl(box((0, 0, 0), (1, 1, 1))))):
        with pytest.raises(importer.ImportFileError, match="triangles"):
            measure(save(name, data))
    monkeypatch.undo()
    monkeypatch.setattr(importer, "MAX_ZIP_ENTRIES", 3)
    with pytest.raises(importer.ImportFileError, match="too many files"):
        measure(save("c.3mf", three_mf(CUBE, **{f"{i}.txt": "x" for i in range(5)})))


def test_damaged_zip_data(save):
    data = bytearray(three_mf(CUBE))
    data[80:120] = zlib.compress(b"junk" * 20)[:10].ljust(40, b"\xff")
    with pytest.raises(importer.ImportFileError):
        measure(save("d.3mf", bytes(data)))


@pytest.mark.parametrize("data", [b"", b"x" * 200, binary_stl(box((0, 0, 0), (1, 1, 1)))[:-9], b"solid a\nvertex 1 2 x\n", b"solid a\nvertex 1 2 3\nendsolid"])
def test_bad_stl(save, data):
    with pytest.raises(importer.ImportFileError):
        measure(save("bad.stl", data))


# --- paths and the stored copy --------------------------------------------


def test_remote_only_reads_the_printforge_folder(save, isolated_home, tmp_path):
    outside = save("o.stl", binary_stl(slotted()))
    root = workspace.home()
    (root / "link.stl").symlink_to(outside)
    for path in (outside, str(root / "link.stl"), str(root / ".." / "o.stl"), "/no/such/file.stl"):
        with pytest.raises(importer.ImportFileError, match="Over HTTP"):
            measure(path, root=root)
    (root / "in.stl").write_bytes(binary_stl(slotted()))
    assert measure(str(root / "in.stl"), root=root)["items"][0]["size"] == [40, 20, 30]


async def test_remote_flag_reaches_the_importer(save, monkeypatch):
    monkeypatch.setattr(server, "REMOTE", True)
    async with Client(server.mcp) as client:
        result = await client.call_tool("import_file", {"path": save("o.stl", binary_stl(slotted())), "views": []})
    assert result.is_error and "Over HTTP" in result.content[0].text


def test_missing_and_wrong_type(save, tmp_path):
    with pytest.raises(importer.ImportFileError, match="no file at"):
        measure(str(tmp_path / "gone.stl"))
    with pytest.raises(importer.ImportFileError, match="reads .3mf, .stl and .scad"):
        measure(save("a.step", b"x"))


async def test_copy_is_kept_and_never_overwrites(save):
    mine = workspace.save_model("Block", "cube(1);")
    also_mine = workspace.save_model("Imported block", "cube(2);")  # the folder an import would like
    a, b = binary_stl(slotted()), binary_stl(box((0, 0, 0), (5, 6, 7)))
    first = measure(save("block.stl", a))
    again = measure(save("block.stl", a))
    other = measure(save("block.stl", b))
    assert first["library_name"] == again["library_name"] == "imported-block-2"
    assert other["library_name"] == "imported-block-3"
    assert measure(first["saved_copy"])["library_name"] == "imported-block-2"  # importing the copy
    assert workspace.load_source(mine) == "cube(1);" and workspace.load_source(also_mine) == "cube(2);"

    meta = workspace.load_meta("imported-block-3")
    assert meta["kind"] == "imported" and meta["file"] == "imported-block-3.stl"
    assert meta["size_mm"] == {"x": 5, "y": 6, "z": 7} and meta["measurements"]["items"]
    assert open(other["saved_copy"], "rb").read() == b
    assert len(workspace.list_models()) == 4
    with pytest.raises(ValueError, match="another name"):
        workspace.save_model("imported block 3", "cube(1);")


# --- SCAD -----------------------------------------------------------------


@needs_openscad
async def test_scad_past_the_chat_limit(save, monkeypatch):
    source = "// Width (mm)\nw = 20; // [10:40]\n" + "// padding\n" * 40_000 + 'color("#C12E1F") cube([w, 10, 5]);'
    assert len(source) > rules.MAX_SOURCE_CHARS
    path = save("big.scad", source)
    async with Client(server.mcp) as client:
        result = await client.call_tool("import_file", {"path": path})
        assert not result.is_error, result.content[0].text
        assert [type(b).__name__ for b in result.content] == ["TextContent", "ImageContent"]
        out = json.loads(result.content[0].text)
        assert out["items"][0]["size"] == [20, 10, 5] and out["parameters"][0]["name"] == "w"
        # A second look uses the stored build.
        monkeypatch.setattr(importer.openscad, "build", lambda *a, **k: pytest.fail("built again"))
        sliced = await client.call_tool("import_file", {"path": path, "slices": [{"axis": "z", "at": 2}]})
        out = json.loads(sliced.content[0].text)
        assert out["slices"][0]["outlines"][0]["size"] == {"x": 20, "y": 10} and out["parameters"]
        assert len(sliced.content) == 1  # no picture unless asked


@pytest.mark.parametrize("line", [
    "use <lib.scad>", "cube(1); include </etc/x.scad>", 'import("a.stl");', 'surface(file="a.png");',
    'import_stl("a.stl");', 'linear_extrude(file="a.dxf", height=1);',
])
def test_scad_that_reads_other_files_is_refused(save, line):
    with pytest.raises(importer.ImportFileError, match="can't be built here"):
        measure(save("x.scad", line + "\ncube(3);"))


@needs_openscad
def test_scad_that_does_not_build(save):
    with pytest.raises(importer.ImportFileError, match="could not build"):
        measure(save("x.scad", "x = cube(1);"))
