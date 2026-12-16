"""The PrintForge MCP server. Runs over stdio: the AI app starts it as a
subprocess, so there is no port and no login."""

import asyncio
import json
import re
from importlib import resources
from pathlib import Path

from mcp.server import MCPServer
from mcp.server.mcpserver import Image
from mcp.server.mcpserver.exceptions import ToolError

from . import __version__, check as check_mod, openscad, params, workspace

TEMPLATES = resources.files("printforge") / "templates"
GUIDE = (resources.files("printforge") / "guide.md").read_text(encoding="utf8")
META_RE = re.compile(r"^//\s*(title|description|tags):\s*(.+?)\s*$", re.IGNORECASE)

INSTRUCTIONS = """\
PrintForge turns OpenSCAD (.scad) code into 3D print files on the user's own machine.

First, know what to make. If the user hasn't said what object they want (e.g. "can you build something?"), don't pick one yourself: ask what they'd like to print and offer 3-4 quick ideas. If they named an object but sizes that matter are missing (what it must fit, hold or mount to), ask up to 3 short questions in one message, each with a suggested default, so they can reply "defaults are fine". Don't call any other PrintForge tool until you know what you're making. Skip the questions when the request is already specific, or they say "surprise me" / "just pick".

Workflow:
1. Call read_guide once per conversation before writing any .scad - it has the rules the checker enforces and how to make models that print well.
2. Optionally start from get_template (some templates have Customizer sliders, some don't).
3. Write a complete, self-contained .scad file and call check_model. Fix every problem it reports and check again until ok is true. When the model builds, check_model also returns pictures of it: look at them and check every requirement the user gave (how many, which way round, what attaches where, rough proportions) before you show it to them. Building is not the same as being right. Ask for extra views (front, side, top...) when a feature could hide behind the default view.
4. Call open_viewer so the user can rotate the model and try the sliders. Tell them: write what to change, click "Copy for AI" and paste it into this chat. The pasted message contains their note and every slider they changed - act on it directly: edit the .scad (put their slider values in as the new defaults), check_model, look again, and open_viewer with the same name to update their page.
5. Call export_model to save .scad/.stl/.3mf files the user can print or upload to MakerWorld.

Sliders are optional. Add Customizer parameters when the user asks for adjustable sizes, or when a size, count or text is something they will likely want to tweak. Don't add them to a model that only makes sense at one size.
"""

mcp = MCPServer("printforge", instructions=INSTRUCTIONS, version=__version__)

# Set by http_server when serving over HTTP. A remote URL can leak, so in that
# mode exports may only go inside the PrintForge folder.
REMOTE = False


def _templates() -> dict[str, dict]:
    out = {}
    for entry in sorted(TEMPLATES.iterdir(), key=lambda e: e.name):
        if not entry.name.endswith(".scad"):
            continue
        source = entry.read_text(encoding="utf8")
        meta = {"name": entry.name.removesuffix(".scad"), "title": "", "description": "", "tags": ""}
        for line in source.splitlines()[:10]:
            if m := META_RE.match(line):
                meta[m.group(1).lower()] = m.group(2)
        visible = [p for p in params.parse(source) if not p.hidden]
        meta["has_parameters"] = bool(visible)
        meta["parameter_count"] = len(visible)
        out[meta["name"]] = {**meta, "source": source}
    return out


def _require_openscad() -> None:
    try:
        openscad.find_openscad()
    except openscad.OpenSCADNotFound as exc:
        raise ToolError(str(exc)) from exc


async def _check(source: str, values: dict | None) -> check_mod.Report:
    _require_openscad()
    return await asyncio.to_thread(check_mod.check, source, values)


def _resolve_source(name: str, source: str | None) -> str:
    if source and source.strip():
        return source
    saved = workspace.load_source(workspace.slugify(name))
    if saved is None:
        raise ToolError(f"No source given and no saved model named {name!r}. Pass the .scad source.")
    return saved


@mcp.tool()
def read_guide() -> str:
    """The PrintForge guide for writing .scad files: the rules check_model enforces,
    how to declare optional Customizer sliders, how to read build errors, and tips for
    models that print well and work on MakerWorld. Read it once before writing a model.
    It starts with how to find out what the user wants before you design anything."""
    return GUIDE


@mcp.tool()
def get_template(name: str = "") -> dict:
    """List the starter models, or get one by name.

    Call with no name to list templates (name, title, description, has_parameters).
    Call with a name to get its full .scad source. Templates are complete, checked,
    MakerWorld-compatible files: use one as a starting point, or as an example of good
    structure. Some have Customizer sliders and some are fixed models.

    Use templates for a model the user asked for. If they haven't said what to make,
    ask them first (you can mention template titles as ideas) instead of picking one."""
    templates = _templates()
    if not name:
        return {"templates": [{k: v for k, v in t.items() if k != "source"} for t in templates.values()]}
    key = name.removesuffix(".scad")
    if key not in templates:
        raise ToolError(f"No template named {name!r}. Available: {', '.join(templates)}")
    return templates[key]


@mcp.tool()
async def check_model(source: str, values: dict | None = None, views: list[str] | None = None) -> list:
    """Validate a .scad file, build it with OpenSCAD, and show you pictures of it.

    Args:
        source: the complete .scad file.
        values: optional parameter overrides, e.g. {"width": 40}, applied before building.
        views: pictures to return when it builds: up to 3 of "iso" (default), "front",
            "back", "side", "top", "bottom".

    Returns a JSON report first: ok, problems (each must be fixed before the model is
    usable), hints (printability and MakerWorld advice, never blocking), the Customizer
    parameters found, the size in mm and the build time. On a build error,
    source_excerpt shows the numbered lines around the error. Call again after every
    fix until ok is true. When ok, the pictures follow: compare them with what the user
    asked for, because a model can build and still be the wrong shape."""
    views = list(dict.fromkeys(views or ["iso"]))[:3]
    bad = [v for v in views if v not in openscad.CAMERA_VIEWS]
    if bad:
        raise ToolError(f"Unknown view(s) {bad}. Use: {', '.join(openscad.CAMERA_VIEWS)}")
    report = await _check(source, values)
    data = report.to_dict()
    if not report.ok or not report.stl:
        return [json.dumps(data, indent=1)]
    images: list = []
    for view in views:
        try:
            png = await asyncio.to_thread(openscad.render_mesh_png, report.stl, view)
        except openscad.BuildError as exc:
            data.setdefault("hints", []).append(f"The {view} picture could not be drawn ({exc}). The model itself is fine.")
            continue
        images.append(Image(data=png, format="png"))
    if images:
        data["pictures"] = (
            f"{len(images)} picture(s) follow ({', '.join(views)}). Before showing the user, check them "
            "against each thing they asked for: count, orientation, what attaches where, proportions."
        )
    return [json.dumps(data, indent=1), *images]


@mcp.tool()
async def open_viewer(name: str, source: str) -> dict:
    """Save the model and open it in the PrintForge viewer in the user's browser.

    The viewer shows the model in 3D with a slider for each Customizer parameter. When
    the user moves a slider, the model rebuilds. They write what to change, click
    "Copy for AI" and paste the message into the chat: it contains their note and the
    slider values they changed, so act on it directly. Opening the same name again
    updates their page.

    Args:
        name: a short model name, e.g. "Wall hook". Also names the folder in ~/PrintForge.
        source: the complete .scad file. It must pass check_model first."""
    report = await _check(source, None)
    if not report.ok:
        raise ToolError("Fix these before opening the viewer:\n- " + "\n- ".join(report.problems))
    slug = workspace.save_model(name, source)
    from . import viewer  # imported lazily so the stdio server starts fast

    url = await asyncio.to_thread(viewer.open_model, slug)
    return {
        "url": url,
        "folder": str(workspace.model_dir(slug)),
        "parameters": len(report.parameters),
        "tell_the_user": "The model is open in your browser. Turn it around and try the sliders. "
        "To ask for changes, write them in the box, click \"Copy for AI\" and paste it here.",
    }


@mcp.tool()
async def export_model(
    name: str,
    source: str | None = None,
    values: dict | None = None,
    formats: list[str] | None = None,
    folder: str | None = None,
) -> dict:
    """Save print-ready files.

    Args:
        name: the model name (same as open_viewer).
        source: the .scad file. Omit to use the last one sent to open_viewer.
        values: parameter values to bake in as the new defaults (e.g. the slider values the user pasted).
        formats: any of "scad", "stl", "3mf", "png". Default ["scad", "stl", "3mf"].
        folder: where to save. Default ~/PrintForge/<name>/exports.

    The .scad keeps its Customizer comments, so it opens with sliders in OpenSCAD and
    on MakerWorld. STL is for any slicer; 3MF is what Bambu Studio prefers."""
    source = _resolve_source(name, source)
    try:
        final = params.apply_values(source, values)
    except params.ParamError as exc:
        raise ToolError(str(exc)) from exc
    report = await _check(final, None)
    if not report.ok:
        raise ToolError("The model doesn't build, so nothing was saved:\n- " + "\n- ".join(report.problems))

    formats = formats or ["scad", "stl", "3mf"]
    allowed = {"scad", "stl", "3mf", "png"}
    if bad := [f for f in formats if f not in allowed]:
        raise ToolError(f"Unknown format(s) {bad}. Use: {', '.join(sorted(allowed))}")

    slug = workspace.slugify(name)
    out_dir = Path(folder).expanduser() if folder else workspace.model_dir(slug) / "exports"
    if REMOTE and folder:
        root = workspace.home().resolve()
        if not out_dir.resolve().is_relative_to(root):
            raise ToolError(f"Over HTTP, exports can only be saved inside {root}. Omit folder to use the default.")
    out_dir.mkdir(parents=True, exist_ok=True)
    files, skipped = [], []
    for fmt in formats:
        path = out_dir / f"{slug}.{fmt}"
        if fmt == "scad":
            path.write_text(final, encoding="utf8")
        elif fmt == "stl":
            path.write_bytes(report.stl)
        else:
            try:
                result = await asyncio.to_thread(
                    openscad.render_png if fmt == "png" else openscad.build,
                    final,
                    *(() if fmt == "png" else (fmt,)),
                )
            except openscad.BuildError as exc:
                skipped.append(f"{fmt}: {exc} {exc.stderr[-300:]}".strip())
                continue
            path.write_bytes(result.data)
        files.append(str(path))
    return {"files": files, "skipped": skipped, "size_mm": report.size_mm, "hints": report.hints}


def run() -> None:
    mcp.run()
