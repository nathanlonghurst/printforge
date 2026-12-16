"""Turn OpenSCAD's stderr into something an AI can act on.

OpenSCAD buries its real complaint under cache statistics, and reports some
fatal problems only as WARNINGs. Without a translation the model reads
"Mixing 2D and 3D objects" and keeps producing the same broken geometry.
"""

import re

# (needle, advice). Matched case-insensitively against stderr; every hit is
# reported, since one broken file often trips several at once.
DIAGNOSES: list[tuple[str, str]] = [
    (
        "not a 3D object",
        "The top-level result is 2D, so nothing can be exported. A 2D shape (square, "
        "circle, polygon, text, or a hull()/offset() of them) must be wrapped in "
        "linear_extrude() or rotate_extrude() BEFORE you difference() or union() it "
        "with any 3D shape.",
    ),
    (
        "Mixing 2D and 3D objects",
        "A boolean operation mixed 2D and 3D children, and the 3D ones were discarded. "
        "Every child of one difference()/union()/intersection() must be the same "
        "dimension. Wrap 2D outlines in linear_extrude() first.",
    ),
    (
        "Can't get font",
        "The requested font is not installed. Omit `font=` to use the default, or use a "
        "family that ships with OpenSCAD such as \"Liberation Sans\" or "
        "\"Liberation Sans:style=Bold\".",
    ),
    (
        "syntax error",
        "The code is not valid OpenSCAD. Check for a missing `;`, an unclosed bracket, "
        "or geometry assigned to a variable - `x = cube(1);` is invalid. Use a module "
        "and call it instead.",
    ),
    (
        "Current top level object is empty",
        "The model produced no geometry. Check that the top-level module is actually "
        "called, and that no difference() subtracted everything away.",
    ),
    (
        "Ignoring unknown module",
        "A module was called that is not defined. Check the spelling, and define it "
        "with `module name() { ... }` before relying on it.",
    ),
    (
        "Ignoring unknown function",
        "A function was called that is not defined. Built-in maths functions are "
        "lowercase (sin, cos, sqrt, max, min, len, ...).",
    ),
    (
        "Ignoring unknown variable",
        "A variable is used but never assigned. Declare it at the top of the file "
        "(as a Customizer parameter if the user should be able to change it).",
    ),
    (
        "Unable to convert",
        "A value had the wrong type, e.g. a vector where a number was expected, or "
        "an undefined value passed into a shape.",
    ),
    (
        "was assigned on line",
        "A variable is assigned twice at the same level. OpenSCAD keeps only the LAST "
        "assignment for the whole scope, so the first one never takes effect. Use a "
        "new name, or compute it in one place.",
    ),
]

# Warnings that mean the export is broken or silently wrong, even though
# OpenSCAD exits 0. Everything else in stderr is advisory.
FATAL_WARNINGS = (
    "Can't get font",
    "Mixing 2D and 3D objects",
    "Ignoring unknown module",
    "Ignoring unknown function",
    "Ignoring unknown variable",
    "Current top level object is empty",
    "not a 3D object",
)

NOISE_PREFIXES = (
    "Geometries in cache",
    "Geometry cache size",
    "CGAL Polyhedrons in cache",
    "CGAL cache size",
    "Total rendering time",
    "Rendering Polygon Mesh",
    "Compiling design",
    "Rendering",
    "Top level object is",
    "Status:",
    "Genus:",
    "Vertices:",
    "Halfedges:",
    "Edges:",
    "Halffacets:",
    "Facets:",
    "Volumes:",
    "Normalized tree",
    "Parsing design",
    "Exporting",
    "Simple:",
    "Bounding box:",
    "Measurements:",
    "Size:",
    "Min:",
    "Max:",
)

LINE_RE = re.compile(r"line (\d+)", re.IGNORECASE)


def clean_stderr(text: str) -> str:
    """Drop OpenSCAD's cache and timing chatter, keep the real messages."""
    return "\n".join(
        line.rstrip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith(NOISE_PREFIXES)
    )


def advice_for(stderr: str) -> list[str]:
    lowered = stderr.lower()
    return [advice for needle, advice in DIAGNOSES if needle.lower() in lowered]


def fatal_warnings(stderr: str) -> list[str]:
    """WARNING/ERROR lines that mean the result can't be trusted."""
    hits = []
    for line in clean_stderr(stderr).splitlines():
        if line.startswith("ERROR") or any(n.lower() in line.lower() for n in FATAL_WARNINGS):
            hits.append(line.strip())
    return hits


def other_warnings(stderr: str) -> list[str]:
    fatal = set(fatal_warnings(stderr))
    return [
        line.strip()
        for line in clean_stderr(stderr).splitlines()
        if line.startswith(("WARNING", "DEPRECATED")) and line.strip() not in fatal
    ]


def numbered(source: str) -> str:
    """Line-numbered listing, so `line N` in an error is actionable."""
    lines = source.splitlines()
    width = len(str(len(lines)))
    return "\n".join(f"{i:>{width}} | {line}" for i, line in enumerate(lines, 1))


def excerpt(source: str, stderr: str, context: int = 3) -> str:
    """The numbered lines around each `line N` the error mentions.

    Sending the whole file back on every failure wastes the model's context on
    a long model; the region around the error is what it needs.
    """
    lines = source.splitlines()
    wanted: set[int] = set()
    for match in LINE_RE.finditer(stderr):
        n = int(match.group(1))
        if 1 <= n <= len(lines):
            wanted.update(range(max(1, n - context), min(len(lines), n + context) + 1))
    if not wanted:
        return ""
    width = len(str(len(lines)))
    out, prev = [], None
    for n in sorted(wanted):
        if prev is not None and n != prev + 1:
            out.append(" " * width + " | ...")
        out.append(f"{n:>{width}} | {lines[n - 1]}")
        prev = n
    return "\n".join(out)
