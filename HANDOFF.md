# PrintForge handoff

Read this first if you are picking up work in this folder (a new chat, or a
sub-agent). The approved plan is `plans/2026-12-16-scad-mcp-server.html`; this
file is the short, current version of it plus what has actually been built.

## What this is

An MCP server people run on their own machine. Their AI app (Claude Desktop,
Claude Code, Cursor...) starts it over stdio and gets tools to write OpenSCAD
models, check them, preview them, let the user play with sliders in a browser,
and export print files. It grew out of `~/Desktop/negatune` (a web prototype
with a fixed OpenAI loop). Negatune is read-only reference: never edit it.

## Decisions (from the owner, 2026-12-16)

1. **Name:** PrintForge, package/command `printforge`. Free on PyPI and GitHub as of 2026-12-16.
2. **Python + the real OpenSCAD program**, which users install. Do NOT use
   openscad-wasm/Node: the owner found it too slow. Make install easy: a
   `printforge setup` wizard, and instructions an AI agent can follow to
   install it for the user (on the README / release page).
3. **The AI sends plain `.scad`.** Customizer sliders are optional. Templates
   matter for quality (negatune's strict template was too restrictive, but it
   helped the AI make good things), so ship several templates, **some with
   parameters and some without**, all MakerWorld (Bambu Lab) compatible. The AI
   adds parameters when the user asks or when it judges they help.
4. **Viewer:** a local page served by the MCP server on 127.0.0.1. Sliders
   rebuild through the installed OpenSCAD; "Copy for AI" copies the user's note
   and changed slider values for them to paste into the chat (no extra tool call;
   the owner rejected a get_feedback round trip).
5. **Install:** release zip on GitHub **and PyPI**, so it's one line:
   `uvx printforge`. The owner has a PyPI account; use PyPI Trusted Publishing
   from GitHub Actions (no token in the repo). The owner must add the trusted
   publisher on pypi.org once.
6. **stdio first, then HTTP.** v0.1.0 shipped stdio only. On 2026-12-16 the owner
   asked for `--http` (ChatGPT + claude.ai connectors): `http_server.py` serves
   Streamable HTTP (stateless, JSON) at `/mcp/<random secret>`, `--tunnel` runs a
   cloudflared quick tunnel and prints the public URL, and `server.REMOTE` limits
   export folders to ~/PrintForge. Tests: tests/test_http.py.

Also: **nothing is pushed to GitHub and nothing is published until the owner
says so.** Test everything locally first.

## Decisions (from the owner, 2026-12-31)

(The plan page has private notes in it, so it stays on the owner's Mac and out of git.) The AI measures an existing file
and makes a clean new model; it never edits someone else's mesh. Whole files come in by
path, not through the chat, so SCAD files on disk have no 300,000 character limit (the
other static rules still apply). A copy is kept, marked as imported.

- **Templates are blank forms, not example objects** (this replaces decision 3 above).
  The AI sends `parameters` and `code` separately; `sections.assemble` lays them out.
- **The AI can start from scratch**: no file or template is needed to make a print.
- **Library:** every print is kept, shown and searchable on the viewer's `/` page and
  through `find_prints`. Only the user can remove one, and it goes to `.trash`.
- **Print files are saved without asking** by `open_viewer` and the page's Save button.
- `printforge library` opens the page with no AI app; setup adds the command.
- **Real components:** the owner asked for Cloudflare or Vercel components. Vercel's Geist
  components aren't on npm, so the page uses Cloudflare's Kumo, with Geist fonts.
- **Spaces and objects** (the owner's words, 2027-01-01): an object is one print; a space is
  several placed together, exported as one file that OpenSCAD puts together.
  - A space is always real: saved and named from the start, never an unsaved placeholder.
    Pasting or dropping onto an object by itself makes a new space.
  - A space has its own copies. Editing them never changes the originals.
  - Taking an object out of a space (trash can, Delete) deletes nothing from the library.
    Copying is Cmd/Ctrl+C and Cmd/Ctrl+V, with no copy button. Each object has a hide button.
  - Home sidebar: Add space and Add folder on top, then Spaces and Objects. Those two open a
    file list (folders and titles, no pictures) in the sidebar, with its own back arrow, and
    leave the pictures on the right alone. There is no Home tab.
  - Deleting: a trash can beside each name in the sidebar, and beside the name of what is open.
    The trash can at the bottom of the home sidebar lists what was deleted, with "Put back";
    dragging a print onto it deletes it. Nothing on the page empties the trash.
  - The top bar says only PrintForge: no breadcrumbs. The back arrow is in the sidebar, beside
    the name of what is open. In a space the sidebar also has "Add object" (not for an
    object by itself: owner, 2027-01-01), which opens the list of objects.
    Filters are Name and Recent; with neither, folder names in order.
- **No "Ask for changes" box on the page** (removed 2026-12-31; replaces the "Copy for AI" part
  of decision 4). People type in their chat. The AI reads what they saved with `find_prints`.
- **New or changed AI tools need the owner's OK first.**

## Layout

```
src/printforge/
  server.py      MCP tools + server instructions (stdio). Lead owns.
  check.py       THE validation pipeline: rules -> OpenSCAD build -> printability hints.
  rules.py       static checks (no include/use/import, brackets, late params...)
  params.py      Customizer parse + apply_values (rewrite defaults in place)
  openscad.py    find the program, build stl/3mf/png, Manifold flag detection
  diagnose.py    stderr -> fatal warnings + "Fix:" advice + numbered excerpt
  importer.py    import_file: read 3MF/STL/SCAD safely, measure, report, load_parts for the viewer
  slicing.py     cut a mesh with a plane: outlines, holes, pocket depth
  stl.py         facet count + bounding box
  scadtext.py    strip comments/strings, brace depth
  workspace.py   ~/PrintForge/<slug>/ (PRINTFORGE_HOME overrides): source, versions
  sections.py    two boxes -> one .scad in the template layout, and split() back again
  colormesh.py   colored parts: read 3MF, recolor, pack for the page, write 3MF/STL
  lettering.py   reads the .csg: fonts that aren't installed, text running off its part
  overhangs.py   undersides that need support, from the mesh
  fit.py         do two placed prints collide, and the gap each way (OpenSCAD intersections)
  library.py     list, search, pictures, print files, folders, trash and restore
  viewer.py      local HTTP viewer: library page, model pages, import, save, download
  space.py       several prints -> one .scad (each print a module, sliders at the top)
  web/           index.html (one page for / and /m/<slug>), app/ and vendor/.
                 app/ is built from ui/ and committed: never edit it by hand.
                 vendor/ (Geist fonts) comes from scripts/vendor_web.py. CI checks both.
  cli.py         `printforge` (stdio server), `--http [--tunnel]`, `setup`, `doctor`
  http_server.py Streamable HTTP mode + cloudflared tunnel
  guide.md       what the AI reads via read_guide
  templates/     parametric.scad and fixed.scad: blank layouts with {{slots}}
ui/              the viewer's source: React + Cloudflare Kumo + three.js. `pnpm build` (never
                 npm). Stage.js is the 3D view, Editor.jsx an object or space, AddPanel.jsx its
                 left sidebar, Home.jsx the home page, prints.jsx what those two share.
docs/            GitHub Pages site (printforge.nathan-longhurst.com/): index.html landing
                 page, install.sh (Mac/Linux), install.ps1 + Install-PrintForge.bat (Windows).
                 Tested on fresh runners by .github/workflows/installer.yml.
tests/
.github/workflows/  ci.yml, release.yml (sub-agent: setup)
```

## The 11 tools

`read_guide`, `get_template(kind="")`,
`check_model(name, code, parameters?, description?, tags?, values?, views?)` (lays out,
builds and saves the model; returns the JSON report, then pictures so the AI always sees
what it made), `import_file(path, name?, part?, slices?, views?)` (measures an existing
3MF/STL/SCAD), `find_prints(query?, name?)`, `open_viewer(name?)` (also writes the print
files), `export_model(name, values?, formats?, folder?)`.

Added 2026-12-31 with the owner's OK: `edit_model(name, edits, views?)` (swap lines, then the
check_model path), `check_fit(first, second, at?, offset?, turn?, values?, space?, views?)`,
`arrange_prints(name, prints, views?)`, `organize_prints(moves)`.

## Contracts between parts

- `check.check(source, values=None) -> Report` (`.ok`, `.problems`, `.hints`,
  `.parameters`, `.size_mm`, `.stl` bytes). Never raises for a bad model;
  raises `openscad.OpenSCADNotFound` if OpenSCAD is missing.
- `params.parse(source) -> list[Param]`; `Param.to_dict()` is what the viewer
  renders. Kinds: `slider` (min/max/step), `number`, `choice` (options
  `[{value,label}]`), `bool`, `text` (max_length), `vector`. Skip `hidden`.
- `params.apply_values(source, {name: value}) -> source`; raises `ParamError`.
- **Folders on disk are the truth.** A folder with `meta.json` is a print; any other is for
  sorting. `workspace.locate(slug)` finds a print wherever it sits (creates nothing), so
  slugs stay unique across folders. Never build a path as `home() / slug`.
- `importer.run(path, name, part, slices, root, pictures) -> (report, stl)`; raises
  `ImportFileError` with a message for the AI. `importer.load_parts(slug)` gives the stored
  file as `colormesh.Part`s in build plate positions.
- Imports live in `imported-<name>/` (`-2`, `-3` if a different file has that name), with
  `kind: "imported"`, `file`, `size_mm` and `measurements` in meta.json. `built.mesh` is
  what OpenSCAD made from an imported .scad. `save_model` refuses to write there.
- `workspace.save_model(name, source) -> slug`, `load_source(slug)`,
  `load_meta(slug)`.
- `viewer.open_model(slug, open_browser=True) -> url`. Starts the server once
  (daemon thread, 127.0.0.1, free port) and returns the page URL.
- `sections.assemble(title, code, parameters, description, tags) -> (source, problems)`;
  `sections.split(source)` gives the same fields back.
- `/api/render/<slug>` returns `colormesh.pack` bytes (JSON header + float32 triangles),
  not STL. `ui/src/mesh.js` unpacks it.
- Colors: a `// color` parameter is a normal value in the .scad. A color written in the
  code is swapped by `meta["colors"]` ({old: new}), which only touches the 3MF and the page.
- A space is a normal print with `meta["space"]`: a list of `{slug, values, colors, item, x, y,
  z, rx, ry, rz}`, placed as `translate([x,y,z]) rotate([rx,ry,rz])` around the print's own
  origin. `POST /api/space/{new,add,rename,save,export}`. Its copies are in
  `<space folder>/objects/<copy>/` and are named `desk-set.cup` everywhere a slug is used. `save_model` drops the list when the AI rewrites the
  code. Imported meshes over 60,000 triangles are placed but not merged, and have no .scad.
- `colormesh.CUT_FACE` is the green OpenSCAD gives uncolored cut faces. It is never a real color.

## Environment

- OpenSCAD on this Mac: `openscad@snapshot` cask (2026.12.14, has Manifold).
  The stable `openscad` cask is **disabled** in Homebrew (fails Gatekeeper since
  2026-09-01), so Mac instructions must say `brew install --cask openscad@snapshot`.
- Python via uv: `uv sync`, `uv run pytest`. Don't use `uv pip`.
- `PRINTFORGE_HOME=/tmp/...` keeps tests out of `~/PrintForge`.

## How to check things

```
uv run pytest                          # all tests
uv run python scripts/e2e_viewer.py    # the page and library, in a real browser
uv run python scripts/e2e_space.py     # spaces; both can run at the same time
# add --browser=firefox or --browser=webkit (Safari's engine); GitHub runs both in browsers.yml
uv run printforge --version
claude mcp add printforge -- uv --directory ~/Desktop/printforge run printforge   # try it live in Claude Code
```

## Status (2026-12-16, end of day)

Released: **v0.1.0** to **v0.2.3** on PyPI and GitHub (github.com/nathanlonghurst/printforge).
Landing page: https://printforge.nathan-longhurst.com/ (GitHub Pages from docs/, domain on the
owner's Cloudflare, proxied; Cloudflare serves the HTTPS certificate).

0.2.0 added: `--http [--tunnel]` (ChatGPT / claude.ai), one-step installers + landing page,
`printforge uninstall`, full uvx path in configs, retry when OpenSCAD segfaults (the 2026.12
snapshot does at random), Geist viewer with favicon. 102 tests; CI on Ubuntu/macOS; installers
tested on fresh macOS, Ubuntu and Windows runners.

Known gaps:
- Never tested on MakerWorld itself or printed. MakerWorld may run OpenSCAD 2021.01; templates
  build on 2021.01 (Ubuntu CI), but AI-written models are checked with the local OpenSCAD.
  Idea: a check that flags post-2021.01 features.
- Windows: pictures need OpenGL. GitHub's runner has none, so windows.yml adds Mesa and they
  work; not yet seen on a physical PC. Claude Desktop on Windows is also untried by a person.
- ChatGPT/claude.ai connector flow not yet tried by a person; Cloudflare quick-tunnel names
  currently take minutes to resolve (PrintForge waits for DNS before showing the link).
- The overhang check is an estimate from the mesh, not a slicer. It was never compared with a print.
- OpenSCAD 2021.01 has no fontmetrics(), so there a missing font still passes.

0.2.1: the AI asks what to build before designing; check_model returns pictures of every
build and tells the AI to compare them with the request; the viewer's "Copy for AI" button
replaces "Send to AI" + get_feedback (5 tools now). Checked with headless Claude sessions.

0.2.2: self-update. `uvx printforge` reuses its first download forever, so on start
(stdio or --http) update.py asks PyPI for the newest version (3 s limit) and, if newer,
downloads it and hands over to `uv tool run printforge==<newest>` (exec; subprocess on
Windows). Offline / slow / failed download -> keeps running the current version. Skipped
for local checkouts, with PRINTFORGE_NO_UPDATE=1, and in the handed-off process. Installers
run `printforge@latest setup`. People on 0.2.0/0.2.1 need `uv cache clean printforge` once.

0.2.3 (2026-12-25):
- .github/workflows/windows.yml: full suite on Windows with Nightly and 2021.01 OpenSCAD,
  scripts/e2e_self_update.py (real hand-off, stdio + offline + --http) and
  scripts/e2e_viewer.py (Playwright CLI clicks through the viewer in Chrome). Both run on a Mac too.
- Windows installs OpenSCAD Nightly (suite: 33 s vs 377 s on 2021.01, which has no Manifold).
- The viewer draws only on change (`draw()` in ui/src/Stage.js); call it after changing the scene.
- Self-update refreshes uv's index first, so updates arrive right after a release.

0.3.0 (2026-12-31): reading existing files, the library with folders, spaces, colors, blank
templates, the React page in ui/, and 11 tools (was 5). The owner's own Claude app and Claude
Code run this folder as `printforge-dev`.

Not released yet (2027-01-01, branch `browser-tests`): spaces and objects as described above,
the new home page and sidebar, own copies per space, hide, copy and paste, and the browser
tests in Firefox and WebKit (.github/workflows/browsers.yml). `do_POST` now reads the whole
body, so the next request on the same connection is never garbled.
- After changing any .py file, the owner must quit and reopen the Claude app. Refreshing only
  updates the page (app.js), and a new page on an old server says "Unknown endpoint."

Next: owner tests from the landing page on a clean machine; then the items above.
