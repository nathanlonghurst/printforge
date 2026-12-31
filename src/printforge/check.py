"""The one validation pipeline: rules, then a real OpenSCAD build, then a
printability review. The MCP tools and the viewer both go through here, so
"it passed check_model" means the same thing everywhere."""

import re
from dataclasses import dataclass, field

from . import diagnose, lettering, openscad, overhangs, params, rules, stl
from .scadtext import strip_code

# Bambu Lab X1/P1 series beds; the A1 mini is smaller, the H2D larger.
BED_MM = 256
MAKERWORLD_SECONDS = 3.0
MAX_FACETS = 1_000_000


@dataclass
class Report:
    ok: bool
    problems: list[str] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    parameters: list[dict] = field(default_factory=list)
    size_mm: dict | None = None
    facets: int | None = None
    pieces: int | None = None
    build_seconds: float | None = None
    source_excerpt: str = ""
    stl: bytes | None = None  # kept off the wire; callers that need the mesh use it
    mesh_3mf: bytes | None = None  # the same mesh with its colors

    def to_dict(self) -> dict:
        out = {
            "ok": self.ok,
            "problems": self.problems,
            "hints": self.hints,
            "parameters": self.parameters,
        }
        if self.size_mm is not None:
            out["size_mm"] = self.size_mm
            out["facets"] = self.facets
            out["pieces"] = self.pieces
            out["build_seconds"] = self.build_seconds
        if self.source_excerpt:
            out["source_excerpt"] = self.source_excerpt
        return out


def check(source: str, values: dict | None = None, timeout: float = openscad.DEFAULT_TIMEOUT, review: bool = True) -> Report:
    """Validate and build. Never raises for a bad model - problems go in the
    report. Raises OpenSCADNotFound if the program is missing, since no
    rewrite of the model can fix that.
    review: also look for trouble in the print itself (overhangs, text off its
    part). The page skips it, because nobody reads hints there."""
    try:
        source = params.apply_values(source, values)
    except params.ParamError as exc:
        return Report(ok=False, problems=[str(exc)])

    problems, hints = rules.check(source)
    try:
        visible = [p.to_dict() for p in params.parse(source) if not p.hidden]
    except Exception:  # a parser bug must never hide the real problems
        visible = []
    if problems:
        return Report(ok=False, problems=problems, hints=hints, parameters=visible)

    has_text = re.search(r"\btext\s*\(", strip_code(source)[0]) is not None
    try:
        result = openscad.build(source, "stl", timeout=timeout, also=("3mf", "csg") if has_text else ("3mf",))
    except openscad.BuildError as exc:
        found = diagnose.fatal_warnings(exc.stderr) if exc.stderr else []
        message = [str(exc)]
        if found:
            message += found[:10]
        elif tail := [ln for ln in (exc.stderr or "").splitlines() if ln.strip()][-5:]:
            message += ["OpenSCAD said:", *tail]
        message += [f"Fix: {a}" for a in diagnose.advice_for(exc.stderr)]
        return Report(
            ok=False,
            problems=message,
            hints=hints,
            parameters=visible,
            source_excerpt=diagnose.excerpt(source, exc.stderr),
        )

    fatal = diagnose.fatal_warnings(result.stderr)
    if fatal:
        return Report(
            ok=False,
            problems=["OpenSCAD built a file, but it is wrong:", *fatal[:10]]
            + [f"Fix: {a}" for a in diagnose.advice_for(result.stderr)],
            hints=hints,
            parameters=visible,
            source_excerpt=diagnose.excerpt(source, result.stderr),
        )

    csg = result.also.get("csg", b"")[: lettering.MAX_CSG].decode("utf8", errors="replace")
    texts = lettering.find(csg) if csg else []
    bad_fonts, notes = lettering.font_problems(texts)
    hints += notes
    if bad_fonts:
        return Report(ok=False, problems=bad_fonts, hints=hints, parameters=visible)

    mesh = stl.measure(result.data)
    if mesh.facets == 0:
        return Report(ok=False, problems=["The model built, but it has no geometry. Make sure a top-level shape or module call exists."], hints=hints, parameters=visible)

    x, y, z = mesh.size
    hints += [f"OpenSCAD: {w}" for w in result.warnings[:5]]
    if max(x, y) > BED_MM or z > BED_MM:
        hints.append(f"The model is {x} x {y} x {z} mm, larger than a {BED_MM} mm print bed. Scale it down or split it into parts.")
    if min(x, y, z) < 0.4:
        hints.append(f"One side is only {min(x, y, z)} mm thick, thinner than a 0.4 mm nozzle can print.")
    if abs(mesh.min[2]) > 0.01:
        hints.append(f"The lowest point is at z = {mesh.min[2]} mm. Most models should sit on the bed at z = 0.")
    if result.seconds > MAKERWORLD_SECONDS:
        hints.append(f"Build took {result.seconds}s. MakerWorld's customizer gives up after about {MAKERWORLD_SECONDS:g}s; lower $fn or simplify if it will be uploaded there.")
    if mesh.pieces and mesh.pieces > 1:
        # Intentional for multi-part prints (a lid beside its box), but far
        # more often a feature that only touches the body along an edge, or
        # floats - which builds fine and then falls off in the slicer.
        hints.append(
            f"The model is {mesh.pieces} separate pieces. That's right for parts printed side by "
            "side (like a lid next to a box). Otherwise some feature isn't joined to the body: "
            "make parts overlap by at least 0.5 mm instead of just touching."
        )
    if mesh.facets > MAX_FACETS:
        hints.append(f"{mesh.facets:,} triangles is very heavy for a slicer. Lower $fn.")
    if review:
        hints += lettering.off_the_part(csg, texts)
        hints += overhangs.hints(result.data)

    return Report(
        ok=True,
        hints=hints,
        parameters=visible,
        size_mm={"x": x, "y": y, "z": z},
        facets=mesh.facets,
        pieces=mesh.pieces,
        build_seconds=result.seconds,
        stl=result.data,
        mesh_3mf=result.also.get("3mf"),
    )
