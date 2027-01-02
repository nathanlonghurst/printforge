"""Use the viewer and the library like a person, in a real browser, with the
Playwright CLI. Needs Node and OpenSCAD.

    uv run python scripts/e2e_viewer.py [--browser=chrome|firefox|webkit]
"""

import io
import time
import zipfile

from e2e_common import SIZE, Browser

BOX = """// title: Demo box
// description: An open box with a colored label
// tags: storage

/* [Size] */
// Width (mm)
inner_width = 80; // [30:5:200]
// Depth (mm)
inner_depth = 60; // [30:5:200]
// Height (mm)
inner_height = 40; // [15:5:150]

/* [Colors] */
// Box color
box_color = "#C12E1F"; // color

/* [Hidden] */
wall = 2;

color(box_color) difference() {
  cube([inner_width + 2 * wall, inner_depth + 2 * wall, inner_height + wall]);
  translate([wall, wall, wall]) cube([inner_width, inner_depth, inner_height + 1]);
}
color("#F2B822") translate([10, -1, 8]) cube([20, 1.5, 10]);
"""


def _block(x: float) -> list:
    """The 12 triangles of a 20 mm cube at x."""
    p = [(x + 20.0 * (i & 1), 20.0 * (i >> 1 & 1), 20.0 * (i >> 2 & 1)) for i in range(8)]
    quads = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    return [t for a, b, c, d in quads for t in ((p[a], p[b], p[c]), (p[a], p[c], p[d]))]


def _two_items(data: bytes) -> bytes:
    """Put both parts on the plate as objects of their own."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as old, zipfile.ZipFile(out, "w") as new:
        for name in old.namelist():
            body = old.read(name)
            if name.endswith(".model"):
                body = body.replace(b'<item objectid="4"/>', b'<item objectid="2"/><item objectid="3"/>')
            new.writestr(name, body)
    return out.getvalue()


def main() -> None:
    pw = Browser("pf-e2e")
    js, wait_for, tmp = pw.js, pw.wait_for, pw.tmp
    from printforge import colormesh, library, viewer, workspace

    source = BOX
    slug = workspace.save_model("Demo box", source)
    url = viewer.open_model(slug, open_browser=False)
    size = SIZE
    with pw:
        pw.open(url)
        first = wait_for(size, "the model to appear")
        print("model shown:", first)

        # Drawing: quiet when idle, busy while dragging, quiet again, and a
        # light/dark switch redraws.
        js("(()=>{window.draws=0;const p=WebGL2RenderingContext.prototype;for(const k of ['drawArrays','drawElements'])"
           "{const f=p[k];p[k]=function(...a){window.draws++;return f.apply(this,a)}}return 1})()")

        def draws_during(action) -> int:
            before = js("window.draws")
            action()
            return js("window.draws") - before

        def drag():
            pw("mousemove", "260", "180")  # empty space, so the camera turns
            pw("mousedown")
            pw("mousemove", "380", "220")
            pw("mouseup")
            end = time.monotonic() + 10  # let the glide finish
            while (seen := js("window.draws")) != (time.sleep(0.5) or js("window.draws")):
                assert time.monotonic() < end, f"still drawing long after the drag: {seen}"

        idle = lambda: time.sleep(2)  # noqa: E731
        counts = [draws_during(f) for f in (idle, drag, idle, lambda: (pw("set-color-scheme", "dark"), time.sleep(1)))]
        print("draws idle / dragging / idle / theme switch:", counts)
        assert counts[0] == 0 and counts[1] > 0 and counts[2] == 0 and counts[3] > 0, counts

        pw("fill", "input[type=number] >> nth=2", "55", "--submit")
        wait_for(f"{size} !== '{first}' && {size}", "the slider change to rebuild the model")
        print("rebuilt:", js(size))

        # Colors: a color parameter, and a picker for the color written in the code.
        pw("fill", ".params .color-row input.mono", "#0044CC")
        pw("fill", ".colors .color-row input.mono", "#00AE42")
        wait_for("!!document.getElementById('save-btn')", "the Save button")
        pw("click", "#save-btn")
        wait_for("!document.getElementById('save-btn')", "the save to finish")
        assert workspace.load_meta(slug)["colors"] == {"#F2B822": "#00AE42"}
        assert 'box_color = "#0044CC"' in workspace.load_source(slug)
        printed = colormesh.read((workspace.model_dir(slug) / "exports" / f"{slug}.3mf").read_bytes())
        assert {p.color for p in printed} == {"#0044CC", "#00AE42"}, printed
        print("saved new colors into the 3MF")
        for view in ("front", "side", "top", "iso"):
            pw("click", f"[data-view={view}]")

        files = {fmt: pw.export(fmt).stat().st_size for fmt in ("scad", "stl", "3mf")}
        print("downloaded:", files)

        workspace.save_model("Demo box", source.replace("inner_height = 40", "inner_height = 70"))
        wait_for(f"{size}.endsWith('72 mm')", "the page to pick up the AI's new version")
        print("page updated itself:", js(size))

        # The library: pictures, search, import, trash and undo.
        workspace.save_model("Coat hook", "// tags: hallway\ncube([10, 20, 30]);")
        cards = "document.querySelectorAll('.print').length"
        assert not js("!!document.querySelector('.position, .hide-btn')"), "an object by itself has nowhere to move"
        pw("click", "#back")
        wait_for("document.querySelectorAll('.print img').length === 2", "a picture of both prints")
        pw("fill", "#search", "hallway")
        wait_for(f"{cards} === 1", "the search to filter")
        pw("fill", "#search", "")
        pw("click", "[data-slug=coat-hook] .trash-btn")
        wait_for(f"{cards} === 1", "the trashed print to go")
        assert not library.exists("coat-hook")
        pw("click", "#undo")
        wait_for(f"{cards} === 2", "undo to bring it back")
        print("library: pictures, search, trash and undo work")

        # Folders are real folders: make one, drag a print in, open, rename, remove.
        assert not js("!!document.getElementById('back')"), "home has nothing to go back to"
        pw("click", "#new-folder")
        pw("fill", "#dialog-name", "Hallway")
        pw("click", "#dialog-ok")
        wait_for("!!document.querySelector('[data-folder=Hallway]')", "the new folder")
        assert (workspace.home() / "Hallway").is_dir()
        pw("drag", "[data-slug=coat-hook] .print-link", "[data-folder=Hallway]")
        wait_for(f"{cards} === 1", "the dragged print to move")
        assert (workspace.home() / "Hallway" / "coat-hook" / "coat-hook.scad").is_file()
        pw("fill", "#search", "coat")
        wait_for("document.querySelector('.print-where')?.textContent === 'In Hallway'", "search to look inside folders")
        pw("fill", "#search", "")
        pw("click", "[data-folder=Hallway]")
        wait_for(f"{cards} === 1 && !!document.querySelector('[data-slug=coat-hook]')", "the folder to open")
        pw("click", "#folder-bar .folder-menu")
        pw("click", "[data-do=rename]")
        pw("fill", "#dialog-name", "Front door")
        pw("click", "#dialog-ok")
        wait_for("document.querySelector('#folder-bar p')?.textContent.endsWith('/Front door')", "the new name")
        assert (workspace.home() / "Front door" / "coat-hook").is_dir()
        pw("click", "[data-slug=coat-hook] .move-btn")
        pw.choose("#dialog-folder", "All prints")
        pw("click", "#dialog-ok")
        wait_for(f"{cards} === 0", "the Move menu to move it out")
        pw("click", "#folder-bar .folder-menu")
        pw("click", "[data-do=remove]")
        wait_for(f"{cards} === 2", "the top level with both prints")
        assert not (workspace.home() / "Front door").exists() and library.exists("coat-hook")
        print("folders: create, drag, search, rename, move out and remove work")

        # Sorting: by name, by recent, and back to the default by unchecking.
        workspace.save_model("Coat hook", "// tags: hallway\ncube([10, 20, 31]);")
        names = "[...document.querySelectorAll('.print h3')].map((n) => n.textContent)"
        pw("click", ".filter-btn")
        pw("click", "[data-order=recent]")
        wait_for(f"{names}[0] === 'Coat hook' && document.querySelector('[data-order=recent]').ariaChecked === 'true'", "newest first")
        workspace.save_model("Demo box", source)
        wait_for(f"{names}[0] === 'Demo box'", "the other one to be newest")
        pw("click", "[data-order=name]")
        wait_for(f"{names}[0] === 'Coat hook' && document.querySelector('[data-order=recent]').ariaChecked === 'false'", "one filter at a time")
        pw("click", "[data-order=name]")
        assert js("[...document.querySelectorAll('[data-order]')].every((o) => o.ariaChecked === 'false')")
        pw("press", "Escape")
        # Spaces and Objects open a file list in the sidebar. The pictures stay.
        titles = "[...document.querySelectorAll('[data-title]')].map((n) => n.textContent)"
        pw("click", "[data-view-link=spaces]")
        wait_for("!!document.getElementById('side-back')", "the list of spaces")
        assert js(f"{titles}.length === 0 && {cards} === 2")
        pw("click", "#side-back")
        pw("click", "[data-view-link=objects]")
        wait_for(f"{titles}.join() === 'Coat hook,Demo box'", "the titles of the objects")
        assert not js("!!document.querySelector('#explorer img')") and js(cards) == 2

        assert js("document.getElementById('open-trash').getBoundingClientRect().right < document.getElementById('home-side').getBoundingClientRect().right"), "the trash can must be in view"
        # Deleting from the sidebar, and putting it back from the trash.
        pw("click", "[aria-label='Delete Coat hook']")
        wait_for(f"{titles}.join() === 'Demo box' && {cards} === 1", "the trash can beside a name")
        pw("click", "#open-trash")
        wait_for("document.querySelectorAll('[data-trashed]').length === 1", "the trash to list it")
        pw("click", ".put-back")
        wait_for(f"{cards} === 2 && !document.querySelector('[data-trashed]')", "it to come back")
        pw("drag", "[data-slug=coat-hook] .print-link", "#open-trash")
        wait_for(f"{cards} === 1", "dragging onto the trash")
        pw("click", ".put-back")
        wait_for(f"{cards} === 2", "it to come back again")
        pw("click", "[data-slug=coat-hook] .print-link")
        pw("click", "#trash-this")
        wait_for(f"location.pathname === '/' && {cards} === 1 && !location.search.includes('trashed')", "deleting an open object to lead home")
        pw("click", "#undo")
        wait_for(f"{cards} === 2", "undo after deleting an open object")
        pw("click", "[data-view-link=objects]")
        wait_for(f"{titles}.length === 2", "the objects again")
        print("deleting from the sidebar and the trash work")
        pw("click", "[data-title=demo-box]")
        wait_for("location.pathname === '/m/demo-box'", "the object behind its title")
        assert js("document.getElementById('logo').parentElement.textContent").startswith("PrintForge") and js("document.getElementById('model-name').textContent") == "Demo box"
        pw("click", "#shelf #back")
        wait_for(f"{cards} === 2 && {titles}.length === 2", "the same list again")
        print("sorting and the file list in the sidebar work")

        two = [colormesh.Part("Lid", "#8E1B22", _block(0)), colormesh.Part("Base", "#F2B822", _block(40))]
        upload = tmp / "Two blocks.3mf"
        upload.write_bytes(_two_items(colormesh.write(two, "Two blocks")))
        pw("click", "#import-btn")
        pw("upload", str(upload))
        wait_for("document.querySelector('.item-row')?.textContent.includes('2 objects')", "the imported file to open")
        whole = wait_for(size, "its size")
        pw.choose(".item-row button", "Lid")
        wait_for(f"{size} !== '{whole}' && {size}", "one object by itself")
        print("imported a 3MF:", whole, "| one object:", js(size))
        colors = js("[...document.querySelectorAll('.colors input.mono')].map((i) => i.value)")
        assert "#8E1B22" in colors, colors

        pw.no_errors()
    print("viewer OK")


if __name__ == "__main__":
    main()
