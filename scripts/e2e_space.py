"""Put several prints in one space, like a person, in a real browser, with the
Playwright CLI. Needs Node and OpenSCAD.

    uv run python scripts/e2e_space.py [--browser=chrome|firefox|webkit]
"""

import time

from e2e_common import SIZE, Browser

CUP = """// title: Cup
/* [Size] */
// Width (mm)
width = 60; // [40:100]
/* [Hidden] */
$fn = 48;
difference() { cylinder(d = width, h = 40); translate([0, 0, 3]) cylinder(d = width - 4, h = 40); }"""
PEG = """// title: Peg
// Width (mm)
width = 10; // [5:20]
// Peg color
paint = "#C12E1F"; // color
color(paint) cube([width, width, 30]);"""
BLOCK = "cube([20, 20, 8]);"


def main() -> None:
    pw = Browser("pf-space")
    js, wait_for = pw.js, pw.wait_for
    from printforge import check, colormesh, library, openscad, space, viewer, workspace

    for name, source in (("Cup", CUP), ("Peg", PEG), ("Block", BLOCK)):
        workspace.save_model(name, source)
    cards = "[...document.querySelectorAll('.object')].map((c) => c.dataset.slug)"
    unfolded = "[...document.querySelectorAll('.object')].filter((c) => c.querySelector('.params')).map((c) => c.dataset.slug)"
    idle = "!document.getElementById('building')"

    def place(slug: str) -> list[float]:
        """Its position and turn, from the Position boxes."""
        card = f".object[data-slug={slug}]"
        if slug not in js(unfolded):
            pw("click", f"{card} .object-name")
        if not js(f"!!document.querySelector('{card} .triple')"):
            pw("click", f"{card} .position-name")
        return [float(v) for v in js(f"[...document.querySelectorAll('{card} .triple input')].map((i) => i.value)")]

    with pw:
        pw.open(viewer.open_library(open_browser=False))
        pw("click", "#new-space")
        wait_for("document.querySelectorAll('.shelf-item').length === 3", "the objects on the left")
        assert js("location.pathname") == "/m/space" and library.exists("space"), "a new space is real from the start"

        # Drag one in, then drop another inside it.
        pw("drag", "[data-shelf=cup]", "#viewer")
        wait_for(f"{SIZE} === '60 × 60 × 40 mm' && {idle}", "the cup")
        x, y, z, *_ = place("cup")
        assert z == 0, z
        pw("click", "[data-view=top]")
        pw("drag", "[data-shelf=peg]", "#viewer")
        wait_for(f"{cards}.length === 2 && {idle}", "the peg")
        assert js(unfolded) == ["peg"], "the first card should fold away"
        peg = place("peg")
        assert peg[2] == 3, f"the peg should stand on the cup's floor: {peg}"
        print("dropped a print inside another:", peg[:3])

        # Move it by its body, and take that back.
        middle = js("(() => { const r = document.querySelector('#viewer').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2] })()")
        pw("click", ".object[data-slug=peg] [aria-label='Turn (°) Z']")
        pw("press", "Escape")
        pw("mousemove", str(middle[0] + 4), str(middle[1] + 4))
        pw("mousedown")
        pw("mousemove", str(middle[0] + 30), str(middle[1] + 4))
        pw("mousemove", str(middle[0] + 64), str(middle[1] + 4))
        pw("mouseup")
        moved = place("peg")
        assert moved != peg and moved[2:] == peg[2:], (peg, moved)
        pw("click", "#topbar")
        pw("press", "ControlOrMeta+z")
        assert place("peg") == peg, "undo"
        print("dragged it:", moved[:3], "and undid it")

        # Exact numbers, a turn, and a slider.
        pw("fill", ".object[data-slug=peg] [aria-label='Move (mm) X']", "12")
        pw("fill", ".object[data-slug=peg] [aria-label='Turn (°) Z']", "90")
        turned = place("peg")
        assert turned[5] == 90 and turned[2] == 3, turned
        pw("fill", ".object[data-slug=peg] .params input[type=number]", "14")
        wait_for(idle, "the new width")

        # + puts it beside the others; duplicate and the Delete key.
        pw("click", "[data-shelf=block] button")
        wait_for(f"{cards}.length === 3 && {idle}", "the block")
        assert place("block")[0] > 30
        pw("click", "#topbar")
        pw("press", "ControlOrMeta+c")
        pw("press", "ControlOrMeta+v")
        wait_for(f"{cards}.length === 4 && {idle}", "the pasted copy")
        pw("click", "#topbar")
        pw("press", "Delete")
        wait_for(f"{cards}.length === 3", "Delete to remove it")
        shown = js(SIZE)
        print("space with 3 prints:", shown)

        # One file for the whole thing, built by OpenSCAD.
        source = pw.export("scad").read_text(encoding="utf8")
        report = check.check(source)
        assert report.ok, report.problems
        numbers = " × ".join(f"{round(report.size_mm[k], 1):g}" for k in "xyz")
        assert f"{numbers} mm" == shown, (numbers, shown)
        assert {p["name"] for p in report.parameters} >= {"cup_width", "peg_width", "peg_paint"}
        assert report.pieces == 2, "the peg should have joined the cup"
        parts = colormesh.read(pw.export("3mf").read_bytes())
        assert "#C12E1F" in {p.color for p in parts}
        assert pw.export("stl").stat().st_size == len(openscad.build(source, "stl").data)
        print("exported one file: OpenSCAD agrees on", numbers)

        # Save it, reload it, find it in the library.
        pw("click", "[aria-label='Hide Cup']")
        wait_for("!!document.querySelector(\"[aria-label='Show Cup']\")", "the cup to hide")
        pw("click", "[aria-label='Show Cup']")
        pw("click", "#save-btn")
        wait_for("!document.getElementById('save-btn')", "the save")
        pw("click", "#close-shelf")
        pw("click", "#rename")
        pw("fill", "#dialog-name", "cup")
        pw("click", "#dialog-ok")
        wait_for("document.getElementById('dialog-error')?.textContent.includes('already')", "the name clash")
        pw("fill", "#dialog-name", "Desk set")
        pw("click", "#dialog-ok")
        wait_for("location.pathname === '/m/desk-set' && !document.getElementById('save-btn')", "the new name")
        assert len(workspace.load_meta("desk-set")["space"]) == 3
        assert {p.suffix for p in (workspace.model_dir("desk-set") / "exports").iterdir()} == {".scad", ".stl", ".3mf"}
        pw("reload")
        wait_for(f"{cards}.length === 3 && {idle} && {SIZE} === '{shown}'", "the saved space to come back")
        assert not js("!!document.getElementById('save-btn')"), "nothing changed, so nothing to save"
        print("saved and reopened")

        # The space has its own cup: changing the original does nothing here, changing the copy does.
        workspace.save_model("Cup", CUP.replace("h = 40", "h = 70"))
        time.sleep(4)
        assert js(SIZE) == shown, "the original must not reach into the space"
        workspace.save_model("Cup", CUP.replace("h = 40", "h = 55"), slug="desk-set.cup")
        space.refresh("desk-set.cup")
        wait_for(f"{SIZE}.endsWith('55 mm')", "the cup's new version")

        # A file from the computer, dropped straight in.
        file = pw.tmp / "Plate.scad"
        file.write_text("cube([30, 30, 2]);")
        pw("drop", "#viewer", f"--path={file}")
        wait_for(f"{cards}.includes('imported-plate') && {idle}", "the dropped file")
        print("dropped a file in")

        pw("click", "#toggle-left")
        pw("click", "#toggle-right")
        time.sleep(0.5)
        assert js("document.querySelector('#viewer').clientWidth === innerWidth"), "both sidebars should close"
        pw("click", "#toggle-right")

        # Adding to an object by itself makes a new space. The object stays as it was.
        pw("click", "#toggle-left")
        wait_for("!!document.getElementById('save-btn')", "the plate to count as a change")
        pw("click", "#save-btn")
        wait_for("!document.getElementById('save-btn')", "the save")
        pw("click", "#back")
        pw("click", "[data-slug=peg] .print-link")
        wait_for(f"{cards}.length === 1 && {idle}", "the peg by itself")
        assert js("document.querySelectorAll('.shelf-item').length") == 0
        assert not js("!!document.getElementById('add-object')"), "only a space has Add object"
        pw("click", "#topbar")
        pw("press", "ControlOrMeta+c")
        pw("press", "ControlOrMeta+v")
        wait_for("location.pathname === '/m/peg-space' && document.title === 'Peg space – PrintForge'", "a new space")
        assert [o["slug"] for o in workspace.load_meta("peg-space")["space"]] == ["peg-space.peg", "peg-space.peg"]
        assert "space" not in workspace.load_meta("peg") and library.trash("peg-space.peg") is None
        wait_for("!!document.getElementById('add-object')", "Add object in the new space")
        print("adding to an object made a space of its own")
        pw.no_errors()
        assert library.entries()  # nothing was lost
    print("space OK")


if __name__ == "__main__":
    main()
