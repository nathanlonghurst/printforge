"""Static rules a .scad file must pass before PrintForge builds it.

Problems block the build. Hints never block; they nudge the model toward
files that print well and open cleanly on MakerWorld.
"""

import re

from . import params as params_mod
from .scadtext import brace_depths, line_of, strip_code

MAX_SOURCE_CHARS = 300_000

INCLUDE_RE = re.compile(r"^\s*(include|use)\s*<([^>]*)>", re.MULTILINE)
FILE_READ_RE = re.compile(r"\b(import|surface)\s*\(")
FN_RE = re.compile(r"\$fn\s*=\s*(\d+(?:\.\d+)?)")
DECL_RE = re.compile(r"^\s*(module|function)\b")
ASSIGN_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*[^=]")

PAIRS = {")": "(", "]": "[", "}": "{"}


def _line_text(source: str, line: int) -> str:
    lines = source.splitlines()
    return lines[line - 1].strip() if 0 < line <= len(lines) else ""


def _check_brackets(stripped: str, source: str, problems: list[str]) -> None:
    stack: list[tuple[str, int]] = []
    for i, ch in enumerate(stripped):
        if ch in "([{":
            stack.append((ch, i))
        elif ch in ")]}":
            if not stack or stack[-1][0] != PAIRS[ch]:
                line = line_of(source, i)
                problems.append(f"Line {line}: unexpected `{ch}` - brackets don't match. `{_line_text(source, line)}`")
                return
            stack.pop()
    if stack:
        ch, i = stack[-1]
        line = line_of(source, i)
        problems.append(f"Line {line}: `{ch}` is never closed. `{_line_text(source, line)}`")


def check(source: str) -> tuple[list[str], list[str]]:
    """Return (problems, hints)."""
    problems: list[str] = []
    hints: list[str] = []

    if not source.strip():
        return ["The file is empty."], hints
    if len(source) > MAX_SOURCE_CHARS:
        return [f"The file is {len(source):,} characters; the limit is {MAX_SOURCE_CHARS:,}. Use loops and modules instead of listing points by hand."], hints

    stripped, _ = strip_code(source)

    for m in INCLUDE_RE.finditer(source):
        line = line_of(source, m.start())
        # A match inside a comment is not a real include.
        if not stripped[m.start():m.end()].strip():
            continue
        problems.append(
            f"Line {line}: `{_line_text(source, line)}` - libraries are not available. "
            "Write self-contained OpenSCAD with built-in shapes and your own modules, so the "
            "file works anywhere, including MakerWorld."
        )

    for m in FILE_READ_RE.finditer(stripped):
        line = line_of(source, m.start())
        problems.append(
            f"Line {line}: `{m.group(1)}()` reads files from disk, which PrintForge blocks. "
            "Build the shape from primitives instead."
        )

    _check_brackets(stripped, source, problems)

    for m in FN_RE.finditer(stripped):
        if float(m.group(1)) > 256:
            line = line_of(source, m.start())
            hints.append(f"Line {line}: $fn = {m.group(1)} is very high and slows builds a lot. 48-96 is smooth enough to print.")

    # Customizer only shows assignments that come before the first module or
    # function, so a "parameter" declared later is invisible to the user.
    depths = brace_depths(stripped)
    seen_decl = False
    late: list[str] = []
    for idx, code in enumerate(stripped.splitlines()):
        if idx < len(depths) and depths[idx] != 0:
            continue
        if DECL_RE.match(code):
            seen_decl = True
        elif seen_decl and (m := ASSIGN_RE.match(code)) and not m.group(1).startswith("$"):
            late.append(m.group(1))
    if late:
        hints.append(
            "These top-level variables come after the first module/function, so they won't appear "
            f"as sliders: {', '.join(late[:8])}. Move them to the top if the user should adjust them."
        )

    if not problems:
        visible = [p for p in params_mod.parse(source) if not p.hidden]
        if not visible:
            hints.append(
                "No Customizer parameters. That's fine for a fixed model. If the user may want to "
                "change sizes, text or counts, declare them at the top with `// [min:max]` ranges."
            )
    return problems, hints
