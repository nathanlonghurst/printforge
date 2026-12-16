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
   rebuild through the installed OpenSCAD; "Send to AI" stores the user's
   values and note for `get_feedback`.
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

## Layout

```
src/printforge/
  server.py      MCP tools + server instructions (stdio). Lead owns.
  check.py       THE validation pipeline: rules -> OpenSCAD build -> printability hints.
  rules.py       static checks (no include/use/import, brackets, late params...)
  params.py      Customizer parse + apply_values (rewrite defaults in place)
  openscad.py    find the program, build stl/3mf/png, Manifold flag detection
  diagnose.py    stderr -> fatal warnings + "Fix:" advice + numbered excerpt
  stl.py         facet count + bounding box
  scadtext.py    strip comments/strings, brace depth
  workspace.py   ~/PrintForge/<slug>/ (PRINTFORGE_HOME overrides): source, versions, feedback.json
  viewer.py      local HTTP viewer (sub-agent: viewer)
  web/           viewer page (Geist look, plain CSS) + vendor/ (three.js, Geist fonts)
                 vendor/ comes from scripts/vendor_web.py (pinned npm versions + sha512);
                 CI runs it with --check. Never hand-copy files into vendor/.
  cli.py         `printforge` (stdio server), `--http [--tunnel]`, `setup`, `doctor`
  http_server.py Streamable HTTP mode + cloudflared tunnel
  guide.md       what the AI reads via read_guide
docs/            GitHub Pages site (nathanlonghurst.github.io/printforge): index.html landing
                 page, install.sh (Mac/Linux), install.ps1 + Install-PrintForge.bat (Windows).
                 Tested on fresh runners by .github/workflows/installer.yml.
  templates/     *.scad starter models (sub-agent: templates)
tests/
.github/workflows/  ci.yml, release.yml (sub-agent: setup)
```

## The 7 tools

`read_guide`, `get_template(name="")`, `check_model(source, values?)`,
`render_preview(source, values?, views?)`, `open_viewer(name, source)`,
`get_feedback(name)`, `export_model(name, source?, values?, formats?, folder?)`.

## Contracts between parts

- `check.check(source, values=None) -> Report` (`.ok`, `.problems`, `.hints`,
  `.parameters`, `.size_mm`, `.stl` bytes). Never raises for a bad model;
  raises `openscad.OpenSCADNotFound` if OpenSCAD is missing.
- `params.parse(source) -> list[Param]`; `Param.to_dict()` is what the viewer
  renders. Kinds: `slider` (min/max/step), `number`, `choice` (options
  `[{value,label}]`), `bool`, `text` (max_length), `vector`. Skip `hidden`.
- `params.apply_values(source, {name: value}) -> source`; raises `ParamError`.
- `workspace.save_model(name, source) -> slug`, `load_source(slug)`,
  `load_meta(slug)`, `save_feedback(slug, values, note)`, `load_feedback(slug)`.
- `viewer.open_model(slug, open_browser=True) -> url`. Starts the server once
  (daemon thread, 127.0.0.1, free port) and returns the page URL.
- Template files start with `// title: ...`, `// description: ...`,
  `// tags: ...` lines; `server._templates()` reads them.

## Environment

- OpenSCAD on this Mac: `openscad@snapshot` cask (2026.12.14, has Manifold).
  The stable `openscad` cask is **disabled** in Homebrew (fails Gatekeeper since
  2026-09-01), so Mac instructions must say `brew install --cask openscad@snapshot`.
- Python via uv: `uv sync`, `uv run pytest`. Don't use `uv pip`.
- `PRINTFORGE_HOME=/tmp/...` keeps tests out of `~/PrintForge`.

## How to check things

```
uv run pytest                          # all tests
uv run printforge --version
claude mcp add printforge -- uv --directory ~/Desktop/printforge run printforge   # try it live in Claude Code
```

## Status (2026-12-16)

Built and tested locally, nothing committed or pushed yet:
- 94 tests pass (`uv run pytest`): core, MCP server via in-memory client,
  viewer HTTP, CLI/setup, all 8 templates at slider extremes.
- End-to-end with a real agent (headless `claude -p` + `--mcp-config` pointing
  at `uv --directory . run printforge`, PRINTFORGE_HOME=/tmp/...): agent read the
  guide, iterated check_model, previewed, opened the viewer; a user moved a
  slider and sent a note (Playwright); a fresh session called get_feedback (which
  returns the saved source so it can edit shape) and exported scad/stl/3mf.
- check_model reports `pieces` and hints when a model is several separate
  bodies (caught floating features in two templates).

Next:
1. Owner tries it in Claude Desktop / Claude Code (`uv run printforge setup --local ~/Desktop/printforge`).
   `--local` registers **`printforge-dev`** (runs this checkout); the published
   `printforge` entry (`uvx printforge`) stays separate and works once it's on PyPI.
   Tests hide the `claude` CLI (conftest) so `setup --yes` never edits the real config.
2. First commit, create the GitHub repo **github.com/nathanlonghurst/printforge** (personal account,
   not an org; `gh` is logged in as nathanlonghurst), add the PyPI trusted publisher, tag v0.1.0 -
   only when the owner says.
3. Later: `--http` mode for ChatGPT.

Update this section and the plan's Progress when you finish something.
