"""Turn the AI's two boxes (parameters, code) into one well-formed .scad file,
and take a saved file apart again so it can be edited.

The layout is the one OpenSCAD's Customizer and MakerWorld read:

    // title / description / tags
    /* [Group] */  parameters, each with a label and a range
    /* [Hidden] */ $fn and constants nobody should see as sliders
    modules, then the calls that draw the model

The blank templates in templates/ hold that layout; nothing here repeats it."""

from __future__ import annotations

import re
from importlib import resources

from . import params
from .scadtext import brace_depths, strip_code

TEMPLATES = resources.files("printforge") / "templates"
KINDS = {
    "parametric": "Sliders, text boxes and color pickers at the top. For anything people will want to adjust or share on MakerWorld.",
    "fixed": "No sliders. For a model that only makes sense at one size.",
}

EXAMPLES = {
    "parametric": {
        "parameters": """/* [Size] */
// Width (mm)
width = 60; // [30:120]
// Number of pegs
pegs = 3; // [1:6]

/* [Look] */
// Style
style = "round"; // [round, square]
// Add a lip at the front
lip = true;
// Text on the front (max 12 letters)
label = "KEYS"; // 12
// Body color
body_color = "#0A2989"; // color""",
        "code": """wall = 3;
gap = width / (pegs + 1);

module body() { ... }
module peg() { ... }

color(body_color) body();
for (i = [1:pegs]) translate([i * gap, 0, 0]) peg();""",
    },
    "fixed": {"parameters": "", "code": """wall = 3;

module body() { ... }

body();"""},
}

HEADER_RE = re.compile(r"^//\s*(title|description|tags):[ \t]*(.*?)\s*$", re.IGNORECASE)
HIDDEN_RE = re.compile(r"^\s*/\*\s*\[\s*hidden\s*\]\s*\*/\s*$", re.IGNORECASE)
GROUP_RE = re.compile(r"^\s*/\*\s*\[.+?\]\s*\*/\s*$")
DECL_RE = re.compile(r"^\s*(module|function)\b")
FN_RE = re.compile(r"^\s*\$fn\s*=", re.MULTILINE)


def template(kind: str) -> str:
    return (TEMPLATES / f"{kind}.scad").read_text(encoding="utf8")


def _one_line(text: str) -> str:
    return " ".join(str(text or "").split())


def _check_parameters(text: str) -> list[str]:
    problems = []
    stripped = strip_code(text)[0].splitlines()
    parsed = {p.line for p in params.parse(text)}
    for number, line in enumerate(text.splitlines(), 1):
        if HIDDEN_RE.match(line):
            problems.append(f"parameters line {number}: leave out [Hidden]. Put hidden constants at the top of `code`; they are hidden for you.")
        code = stripped[number - 1].strip() if number <= len(stripped) else ""
        if code and number not in parsed:
            problems.append(
                f"parameters line {number}: `{line.strip()[:80]}` is not a parameter. Only `name = value; // [min:max]` lines with "
                "plain values, their `// label` lines and `/* [Group] */` headings go here. Shapes, modules and calculations go in `code`."
            )
    return problems[:8]


def _unused(text: str, code: str) -> list[str]:
    body = strip_code(code)[0]
    return [p.name for p in params.parse(text) if not re.search(rf"(?<![\w$]){re.escape(p.name)}(?!\w)", body)]


def assemble(title: str, code: str, parameters: str = "", description: str = "", tags: str = "") -> tuple[str, list[str]]:
    """Return (source, problems). The source is only good when problems is empty."""
    parameters, code = (parameters or "").strip("\n"), (code or "").strip("\n")
    if not code.strip():
        return "", ["`code` is empty. Put the modules there, and call the main one at the end."]
    problems = _check_parameters(parameters)
    if not problems and (unused := _unused(parameters, code)):
        problems.append(f"These parameters do nothing: {', '.join(unused)}. Use each one in `code`, or remove it.")
    has_params = bool(parameters.strip())
    if has_params and not problems and not params.parse(parameters):
        problems.append("`parameters` has no `name = value;` line. Leave it empty for a model without sliders.")
    if problems:
        return "", problems
    fields = {
        "title": _one_line(title) or "Model",
        "description": _one_line(description),
        "tags": _one_line(tags),
        "parameters": parameters,
        "quality": "" if FN_RE.search(strip_code(code)[0]) else "$fn = 64;",
        "code": code,
    }
    text = template("parametric" if has_params else "fixed")
    out = re.sub(r"\{\{(\w+)\}\}", lambda m: fields[m.group(1)], text)
    out = "\n".join(ln for ln in out.split("\n") if not re.fullmatch(r"// (description|tags): ", ln))
    return re.sub(r"(/\* \[Hidden\] \*/)\n\n+", r"\1\n", out).rstrip() + "\n", []


def split(source: str) -> dict:
    """{title, description, tags, parameters, code} of a saved file. Works on
    files PrintForge didn't lay out too, as well as their order allows."""
    lines = source.splitlines()
    out = {"title": "", "description": "", "tags": ""}
    start = 0
    while start < len(lines) and (not lines[start].strip() or HEADER_RE.match(lines[start])):
        if m := HEADER_RE.match(lines[start]):
            out[m.group(1).lower()] = m.group(2)
        start += 1
    rest = lines[start:]
    stripped = strip_code("\n".join(rest))[0]
    depths = brace_depths(stripped)
    stripped_lines = stripped.splitlines()
    found = [p for p in params.parse("\n".join(rest)) if not p.hidden]
    end = 0
    if found:
        end = found[-1].line
        # anything before the last slider that isn't a slider (a calculation, a call) can't stay above it
        lines_ok = {p.line for p in params.parse("\n".join(rest))}
        for i in range(end):
            if stripped_lines[i].strip() and (i + 1) not in lines_ok or depths[i]:
                end = i
                break
    code = rest[end:]
    while code and (not code[0].strip() or HIDDEN_RE.match(code[0])):
        code.pop(0)
    out["parameters"] = "\n".join(rest[:end]).strip("\n")
    out["code"] = "\n".join(code).strip("\n")
    return out
