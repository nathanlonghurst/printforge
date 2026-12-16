"""The PrintForge MCP server. Runs over stdio: the AI app starts it as a
subprocess, so there is no port and no login."""

import asyncio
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
3. Write a complete, self-contained .scad file and call check_model. Fix every problem it reports and check again until ok is true.
4. Call render_preview and look at the picture. If it doesn't look like what the user asked for, fix the geometry.
5. Call open_viewer so the user can rotate the model, move the sliders and send you a note. Then ask them to click "Send to AI" when done and call get_feedback.
6. Call export_model to save .scad/.stl/.3mf files the user can print or upload to MakerWorld.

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
async def check_model(source: str, values: dict | None = None) -> dict:
    """Validate a .scad file and build it with OpenSCAD.

    Args:
        source: the complete .scad file.
        values: optional parameter overrides, e.g. {"width": 40}, applied before building.

    Returns ok, problems (each must be fixed before the model is usable), hints
    (printability and MakerWorld advice, never blocking), the Customizer parameters
    found, the size in mm, and the build time. On a build error, source_excerpt shows
    the numbered lines around the error. Call again after every fix until ok is true."""
    return (await _check(source, values)).to_dict()


@mcp.tool()
async def render_preview(source: str, values: dict | None = None, views: list[str] | None = None) -> list:
    """Render pictures of the model so you can see whether it looks like what the user asked for.

    Args:
        source: the complete .scad file.
        values: optional parameter overrides.
        views: up to 3 of "iso" (default), "front", "back", "side", "top", "bottom".

    A model can build without errors and still be the wrong shape; look at the picture
    and fix the geometry if it doesn't match the request."""
    _require_openscad()
    views = (views or ["iso"])[:3]
    bad = [v for v in views if v not in openscad.CAMERA_VIEWS]
    if bad:
        raise ToolError(f"Unknown view(s) {bad}. Use: {', '.join(openscad.CAMERA_VIEWS)}")
    try:
        source = params.apply_values(source, values)
    except params.ParamError as exc:
        raise ToolError(str(exc)) from exc
    report = await asyncio.to_thread(check_mod.check, source, None)
    if not report.ok:
        raise ToolError("The model does not build, so there is nothing to show:\n- " + "\n- ".join(report.problems))
    images: list = []
    for view in views:
        try:
            result = await asyncio.to_thread(openscad.render_png, source, view)
        except openscad.BuildError as exc:
            raise ToolError(f"The model builds, but the {view} picture failed: {exc}\n{exc.stderr[-800:]}") from exc
        images.append(Image(data=result.data, format="png"))
    size = report.size_mm or {}
    images.append(f"Views: {', '.join(views)}. Size: {size.get('x')} x {size.get('y')} x {size.get('z')} mm.")
    return images


@mcp.tool()
async def open_viewer(name: str, source: str) -> dict:
    """Save the model and open it in the PrintForge viewer in the user's browser.

    The viewer shows the model in 3D with a slider for each Customizer parameter. When
    the user moves a slider, the model rebuilds. They can type a note and click
    "Send to AI"; read it with get_feedback. Opening the same name again updates the page.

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
        "tell_the_user": "The model is open in your browser. Turn it around, try the sliders, "
        "and click \"Send to AI\" with a note when you're ready.",
    }


@mcp.tool()
def get_feedback(name: str) -> dict:
    """Read what the user sent from the viewer: their slider values, their note, and
    the model's current .scad source.

    Returns has_feedback false if they haven't clicked "Send to AI" yet. new is true
    the first time you read a given message. To apply only their slider values, pass
    them as `values` to export_model (no source needed). If the note asks for a change
    to the shape, edit the returned source, check_model it, then open_viewer again."""
    slug = workspace.slugify(name)
    source = workspace.load_source(slug)
    if source is None:
        known = [m.get("name") for m in workspace.list_models()[:10]]
        raise ToolError(f"No model named {name!r}. Recent models: {', '.join(map(str, known)) or 'none'}")
    data = workspace.load_feedback(slug)
    if data is None:
        return {"has_feedback": False, "note": "The user hasn't sent anything from the viewer yet.", "source": source}
    return {
        "has_feedback": True,
        "new": not data.get("read"),
        "values": data.get("values", {}),
        "note": data.get("note", ""),
        "for_model_version": data.get("model_version"),
        "current_model_version": workspace.load_meta(slug).get("version"),
        "source": source,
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
        values: parameter values to bake in as the new defaults (e.g. from get_feedback).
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
