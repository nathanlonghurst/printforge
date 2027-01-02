# PrintForge

PrintForge is an MCP server that lets an AI app design, check, preview and
export 3D-printable OpenSCAD models, running entirely on your own machine.
Point Claude Desktop, Claude Code, Cursor or any other MCP client at it, and
the AI can write `.scad` code, validate and build it with the real OpenSCAD
program, see pictures of every build to check it looks right, open an
interactive 3D viewer with sliders in your browser, and export print-ready `.scad` / `.stl` / `.3mf` files
— including files that work with MakerWorld's Customizer.

**Just want to use it?** Go to **https://printforge.nathan-longhurst.com/**:
one copy-paste (Mac/Linux) or one download (Windows) installs everything and
connects Claude Desktop, with optional ChatGPT support.

> Installing with an AI agent? Point it at
> [INSTALL-FOR-AGENTS.md](INSTALL-FOR-AGENTS.md).

## Requirements

- [OpenSCAD](https://openscad.org/downloads.html) installed and on your PATH
  (or set `OPENSCAD_BIN`).
- [uv](https://docs.astral.sh/uv/) (recommended), or Python 3.11+.

## Quick start

```
uvx printforge setup
```

This installs OpenSCAD if it's missing (with your permission), configures
Claude Desktop / Claude Code / Cursor, and checks that everything works.
`uvx printforge uninstall` removes it from those apps again.

Prefer to do it by hand? See the manual config snippets below.

### Claude Desktop (manual)

Add this to your `claude_desktop_config.json` (macOS:
`~/Library/Application Support/Claude/claude_desktop_config.json`, Windows:
`%APPDATA%\Claude\claude_desktop_config.json`, Linux:
`~/.config/Claude/claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "printforge": {
      "command": "uvx",
      "args": ["printforge"]
    }
  }
}
```

Restart Claude Desktop afterwards.

### Claude Code (manual)

```
claude mcp add printforge -- uvx printforge
```

### Cursor (manual)

Add the same shape to `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "printforge": {
      "command": "uvx",
      "args": ["printforge"]
    }
  }
}
```

## Which apps work

| App | Status |
| --- | --- |
| Claude Desktop | Works, including on the free plan |
| Claude Code | Works (`claude mcp add`) |
| Cursor | Works |
| Other stdio MCP clients | Should work — PrintForge speaks standard MCP over stdio |
| ChatGPT | Works with `printforge --http --tunnel` (developer mode; needs a paid plan) |
| claude.ai (web, and Desktop custom connectors) | Works with `printforge --http --tunnel` |

## ChatGPT and claude.ai (HTTP mode)

ChatGPT and claude.ai connect from the cloud, so they need a public `https`
URL that reaches your computer. PrintForge can make one with Cloudflare's free
quick tunnel (no account):

```
brew install cloudflared            # Windows: winget install --id Cloudflare.cloudflared
uvx printforge --http --tunnel
```

It prints a URL like `https://some-words.trycloudflare.com/mcp/<secret>`.

- **ChatGPT:** turn on developer mode, add a custom app/connector, paste the
  URL, choose **No authentication**.
- **claude.ai:** Settings → Connectors → **Add custom connector**, paste the URL.

Keep the window open while you use it; the URL changes every time you start it.
OpenSCAD still runs on your computer, the viewer still opens in your browser,
and exports still go to `~/PrintForge`. Anyone with the full URL can use
PrintForge on your computer, so don't share it. Over HTTP, exports can only be
saved inside the PrintForge folder.

`printforge --http` without `--tunnel` serves on `http://127.0.0.1:8790/mcp/<secret>`
for local clients, or for your own tunnel or reverse proxy.

## The 11 tools

| Tool | What it does |
| --- | --- |
| `read_guide` | The modeling guide: rules the checker enforces, Customizer tips, printability advice |
| `get_template(kind="")` | The two blank layouts models are built from: with sliders, or without |
| `check_model(name, code, parameters?, description?, tags?, values?, views?)` | Put the sliders and the shape code into the right layout, build it with OpenSCAD and save it to your library; reports problems, hints, size, parameters, plus pictures (iso/front/back/side/top/bottom) so the AI sees what it built |
| `edit_model(name, edits, views?)` | Change a few lines of a saved model, with the same checks |
| `import_file(path, name?, part?, slices?, views?)` | Measure a 3MF, STL or SCAD file you already have: sizes, parts, colors, slot depth and pictures. Keeps a copy in `~/PrintForge` |
| `find_prints(query?, name?)` | Search your saved prints, or open one to change it or reuse its sizes |
| `check_fit(first, second, at?, offset?, turn?, values?)` or `check_fit(space)` | Do two prints collide, and how big is the gap each way? |
| `arrange_prints(name, prints, views?)` | Put several prints together in one space, and report any that collide |
| `organize_prints(moves)` | Sort prints into folders |
| `open_viewer(name?)` | Open a print in the local 3D viewer and save its `.scad`, `.stl` and `.3mf` files. With no name, opens your library |
| `export_model(name, values?, formats?, folder?)` | Save files to another folder, in another format, or with other values |

`check_model` also warns about things you would only notice after printing: undersides that
need support, text that runs off its part, and fonts that aren't installed on your computer.

## The viewer

`open_viewer` starts a small local web server on `127.0.0.1` (a free port,
chosen automatically) and opens your browser to a page showing the model in
3D. Drag to rotate, move any Customizer sliders to rebuild the model through
your installed OpenSCAD, and click **Save** to keep your settings. To change
anything else, just ask in your chat. The AI starts from what you saved.

**Colors.** Pick a color for each part of the model, from common filament colors or
any other. **Save** keeps your sliders and colors, and writes new print files. The
3MF has one part per color.

**Several objects in one space.** Click **Add space**, then
**Add object**, and drag objects into the 3D view or click **+**. A space keeps its own copies, so
changing them never changes the originals. Drop one onto another to stand it on top or inside. Drag to move, or use the
arrows and the **Turn** tool. Each print keeps its own sliders and colors on the right.
The eye hides an
object while you work, the trash can takes it out of the space, and Cmd+C / Cmd+V (Ctrl on
Windows) copies it. **Save** keeps the arrangement, and **Export** writes it all as one
`.scad`, `.stl` or `.3mf`, put together by OpenSCAD.

**Your library.** The home page shows your spaces and objects, with search and sorting.
Drop a 3MF, STL or SCAD file on it to view it in color. Make folders and drag prints
into them: they are real folders in `~/PrintForge`, so you can also sort them in Finder
or File Explorer. The trash can beside a name
deletes it, and the one at the bottom of the sidebar lets you put it back (the files are in
`~/PrintForge/.trash`). To open the library without an AI app:

```
uvx printforge library
```

`printforge setup` also adds a `printforge` command, so `printforge library` works.

## Where files go

Models live under `~/PrintForge/<model-name>/` — the current source, every
saved version, and the print files in `exports/`. Imported files are kept as
`imported-<name>`.
Override the location with the `PRINTFORGE_HOME` environment variable.

## Updates

PrintForge keeps itself current. Each time your AI app starts it, it asks PyPI
whether there's a newer version (for at most 3 seconds) and switches to it if
so. With no internet it just starts the version you have. To turn this off, set
`PRINTFORGE_NO_UPDATE=1` in the server's environment.

On 0.2.0 or 0.2.1, which came before this, update once with
`uv cache clean printforge` and restart your AI app.

## Templates

PrintForge has two blank templates, both in the layout MakerWorld (Bambu Lab) reads:
one with sliders at the top, one without. The AI sends the sliders and the shape
code separately, and PrintForge puts them in the right places. Just describe what
you want.

## Troubleshooting

**OpenSCAD not found.** Install it from
<https://openscad.org/downloads.html> (macOS:
`brew install --cask openscad@snapshot` — the stable `openscad` cask is
disabled in Homebrew). If it's installed somewhere unusual, set the
`OPENSCAD_BIN` environment variable to the full path of the OpenSCAD binary.

**Not sure what's wrong?** Run:

```
uvx printforge doctor
```

It reports the PrintForge and Python versions, whether OpenSCAD was found
(and whether it has the fast Manifold backend), a test build, a test PNG
render, where your models folder is, and which AI app configs already know
about PrintForge. Add `--json` for machine-readable output.

## Development

```
uv sync
uv run pytest
```

Try a local checkout without publishing anything. `--local` registers it as
**`printforge-dev`**, next to the published `printforge` entry, so you can keep
both and compare:

```
uv run printforge setup --local "$(pwd)"
```

or by hand for Claude Code:

```
claude mcp add --scope user printforge-dev -- uv --directory "$(pwd)" run printforge
```

Edits to the checkout take effect the next time the AI app starts the server
(restart Claude Desktop, or start a new Claude Code session).

The viewer is a React page in `ui/`, using Cloudflare's Kumo components and three.js. The
built page is committed in `src/printforge/web/app/` and ships inside the package, so people
who use PrintForge don't need Node. After changing `ui/`, build it again:

```
cd ui && pnpm install && pnpm build
```

Test it in a real browser with the Playwright CLI:

```
uv run python scripts/e2e_viewer.py
uv run python scripts/e2e_space.py
```

The Geist fonts are committed in `src/printforge/web/vendor/`. To re-create or upgrade them
from the pinned npm version (checked by sha512):

```
uv run python scripts/vendor_web.py          # fetch and write
uv run python scripts/vendor_web.py --check  # verify, as CI does
```
