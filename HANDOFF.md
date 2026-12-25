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
  workspace.py   ~/PrintForge/<slug>/ (PRINTFORGE_HOME overrides): source, versions
  viewer.py      local HTTP viewer (sub-agent: viewer)
  web/           viewer page (Geist look, plain CSS) + vendor/ (three.js, Geist fonts)
                 vendor/ comes from scripts/vendor_web.py (pinned npm versions + sha512);
                 CI runs it with --check. Never hand-copy files into vendor/.
  cli.py         `printforge` (stdio server), `--http [--tunnel]`, `setup`, `doctor`
  http_server.py Streamable HTTP mode + cloudflared tunnel
  guide.md       what the AI reads via read_guide
docs/            GitHub Pages site (printforge.nathan-longhurst.com/): index.html landing
                 page, install.sh (Mac/Linux), install.ps1 + Install-PrintForge.bat (Windows).
                 Tested on fresh runners by .github/workflows/installer.yml.
  templates/     *.scad starter models (sub-agent: templates)
tests/
.github/workflows/  ci.yml, release.yml (sub-agent: setup)
```

## The 5 tools

`read_guide`, `get_template(name="")`, `check_model(source, values?, views?)`
(returns the JSON report, then pictures of the built mesh so the AI always sees
what it made), `open_viewer(name, source)`,
`export_model(name, source?, values?, formats?, folder?)`.

## Contracts between parts

- `check.check(source, values=None) -> Report` (`.ok`, `.problems`, `.hints`,
  `.parameters`, `.size_mm`, `.stl` bytes). Never raises for a bad model;
  raises `openscad.OpenSCADNotFound` if OpenSCAD is missing.
- `params.parse(source) -> list[Param]`; `Param.to_dict()` is what the viewer
  renders. Kinds: `slider` (min/max/step), `number`, `choice` (options
  `[{value,label}]`), `bool`, `text` (max_length), `vector`. Skip `hidden`.
- `params.apply_values(source, {name: value}) -> source`; raises `ParamError`.
- `workspace.save_model(name, source) -> slug`, `load_source(slug)`,
  `load_meta(slug)`.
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

## Status (2026-12-16, end of day)

Released: **v0.1.0**, **v0.2.0** and **v0.2.1** on PyPI and GitHub (github.com/nathanlonghurst/printforge).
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
- No overhang/support check.

0.2.1: the AI asks what to build before designing; check_model returns pictures of every
build and tells the AI to compare them with the request; the viewer's "Copy for AI" button
replaces "Send to AI" + get_feedback (5 tools now). Checked with headless Claude sessions.

0.2.2: self-update. `uvx printforge` reuses its first download forever, so on start
(stdio or --http) update.py asks PyPI for the newest version (3 s limit) and, if newer,
downloads it and hands over to `uv tool run printforge==<newest>` (exec; subprocess on
Windows). Offline / slow / failed download -> keeps running the current version. Skipped
for local checkouts, with PRINTFORGE_NO_UPDATE=1, and in the handed-off process. Installers
run `printforge@latest setup`. People on 0.2.0/0.2.1 need `uv cache clean printforge` once.

Unreleased (branch windows-e2e, 2026-12-25), planned as 0.2.3:
- .github/workflows/windows.yml: full suite on Windows with Nightly and 2021.01 OpenSCAD,
  scripts/e2e_self_update.py (real hand-off, stdio + offline + --http) and
  scripts/e2e_viewer.py (Playwright CLI clicks through the viewer in Chrome). Both run on a Mac too.
- Windows installs OpenSCAD Nightly (suite: 33 s vs 377 s on 2021.01, which has no Manifold).
- The viewer draws only on change (requestRender in app.js); call it after changing the scene.
- Self-update refreshes uv's index first, so updates arrive right after a release.

Next: owner tests from the landing page on a clean machine; then the items above.
