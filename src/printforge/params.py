"""Read and write OpenSCAD Customizer parameters in a plain .scad file.

This is the same comment syntax OpenSCAD's own Customizer and MakerWorld's
Parametric Model Maker read, so one file drives the PrintForge viewer, the
desktop app and a MakerWorld listing:

    /* [Size] */                       group heading
    // Hook width (mm)                 label (comment line directly above)
    width = 20; // [10:60]             slider, min:max
    wall = 2;   // [1:0.5:5]           slider, min:step:max
    size = 10;  // [5:Small, 10:Large] dropdown with labels
    shape = "round"; // [round, square] dropdown of strings
    label = "Hi"; // 12                text box, max length 12
    paint = "#C12E1F"; // color        color picker (MakerWorld's syntax)
    hollow = true;                     checkbox
    count = 3;                         plain number box
    /* [Hidden] */                     not shown to the user

Only top-level assignments of a literal value before the first `module` or
`function` count, matching the Customizer convention. Everything here is
optional: a file with no parameters is still a valid model.
"""

import json
import math
import re
from dataclasses import asdict, dataclass, field

from .scadtext import brace_depths, strip_code

GROUP_RE = re.compile(r"^\s*/\*\s*\[(.+?)\]\s*\*/\s*$")
LABEL_RE = re.compile(r"^\s*//\s?(.*?)\s*$")
ASSIGN_RE = re.compile(r"^(\s*)([A-Za-z_][A-Za-z0-9_]*)(\s*=\s*)(.+?)(\s*;)(.*)$")
DECL_RE = re.compile(r"^\s*(module|function)\b")
NUMBER_RE = re.compile(r"^-?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?$")
STRING_RE = re.compile(r'^"((?:[^"\\]|\\.)*)"$')
VECTOR_RE = re.compile(r"^\[\s*(-?[\d.eE+-]+\s*(,\s*-?[\d.eE+-]+\s*)*)?\]$")

COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

HIDDEN_GROUPS = {"hidden"}


class ParamError(ValueError):
    pass


@dataclass
class Param:
    name: str
    kind: str  # "slider" | "number" | "choice" | "bool" | "text" | "color" | "vector"
    value: float | int | str | bool | list
    label: str = ""
    group: str = "Parameters"
    hidden: bool = False
    min: float | None = None
    max: float | None = None
    step: float | None = None
    max_length: int | None = None
    options: list[dict] = field(default_factory=list)
    line: int = 0

    def to_dict(self) -> dict:
        data = asdict(self)
        return {k: v for k, v in data.items() if v not in (None, [], "") or k in ("value", "label")}


def format_number(value: float) -> str:
    if isinstance(value, bool):
        raise ParamError("expected a number, got a boolean")
    if not math.isfinite(value):
        raise ParamError("number must be finite")
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.6f}".rstrip("0").rstrip(".")


def _num(text: str) -> float | int:
    value = float(text)
    return int(value) if value.is_integer() and "." not in text and "e" not in text.lower() else value


def _literal(raw: str) -> tuple[str, object] | None:
    raw = raw.strip()
    if raw in ("true", "false"):
        return "bool", raw == "true"
    if NUMBER_RE.match(raw):
        return "number", _num(raw)
    if m := STRING_RE.match(raw):
        return "text", re.sub(r"\\(.)", r"\1", m.group(1))
    if VECTOR_RE.match(raw):
        inner = raw.strip()[1:-1].strip()
        return "vector", [_num(x.strip()) for x in inner.split(",")] if inner else []
    return None


def _parse_options(body: str, value_kind: str) -> list[dict] | None:
    items = [s.strip() for s in body.split(",") if s.strip()]
    if not items:
        return None
    options = []
    for item in items:
        if ":" in item:
            val, label = item.split(":", 1)
            val, label = val.strip(), label.strip()
        else:
            val = label = item
        if value_kind == "number":
            if not NUMBER_RE.match(val):
                return None
            options.append({"value": _num(val), "label": label})
        else:
            options.append({"value": val.strip('"'), "label": label.strip('"')})
    return options


def _apply_annotation(param: Param, annotation: str) -> None:
    annotation = annotation.strip()
    if not annotation:
        return
    if param.kind == "text" and re.fullmatch(r"\d+", annotation):
        param.max_length = int(annotation)
        return
    if param.kind == "text" and annotation.lower() == "color" and COLOR_RE.match(str(param.value)):
        param.kind = "color"
        return
    m = re.fullmatch(r"\[(.*)\]", annotation)
    if not m:
        return
    body = m.group(1).strip()
    if param.kind == "number":
        parts = [p.strip() for p in body.split(":")]
        if "," not in body and all(NUMBER_RE.match(p) for p in parts) and len(parts) in (1, 2, 3):
            nums = [float(p) for p in parts]
            if len(nums) == 1:
                param.min, param.max = 0.0, nums[0]
            elif len(nums) == 2:
                param.min, param.max = nums
            else:
                param.min, param.step, param.max = nums
            param.kind = "slider"
            return
    if param.kind in ("number", "text"):
        options = _parse_options(body, param.kind)
        if options:
            param.options = options
            param.kind = "choice"


def parse(source: str) -> list[Param]:
    """Every Customizer parameter in the file, in order (hidden ones included)."""
    stripped, _ = strip_code(source)
    depths = brace_depths(stripped)
    lines = source.splitlines()
    stripped_lines = stripped.splitlines()
    params: list[Param] = []
    group = "Parameters"
    pending_label = ""

    for idx, line in enumerate(lines):
        depth = depths[idx] if idx < len(depths) else 0
        if depth != 0:
            pending_label = ""
            continue
        if m := GROUP_RE.match(line):
            group = m.group(1).strip()
            pending_label = ""
            continue
        code = stripped_lines[idx] if idx < len(stripped_lines) else ""
        if DECL_RE.match(code):
            break
        if not code.strip():
            if m := LABEL_RE.match(line):
                pending_label = m.group(1)
            elif not line.strip():
                pending_label = ""
            continue
        m = ASSIGN_RE.match(line)
        if not m:
            pending_label = ""
            continue
        name, raw, trailing = m.group(2), m.group(4), m.group(6)
        literal = _literal(raw)
        if literal is None:
            pending_label = ""
            continue
        kind, value = literal
        param = Param(
            name=name,
            kind=kind,
            value=value,
            label=pending_label or name.replace("_", " ").capitalize(),
            group=group,
            hidden=group.strip().lower() in HIDDEN_GROUPS,
            line=idx + 1,
        )
        comment = trailing.strip()
        if comment.startswith("//"):
            _apply_annotation(param, comment[2:])
        params.append(param)
        pending_label = ""
    return params


def defaults(source: str) -> dict:
    return {p.name: p.value for p in parse(source)}


def _encode(param: Param, value) -> str:
    kind = param.kind
    if kind == "choice":
        allowed = [o["value"] for o in param.options]
        match = next((a for a in allowed if a == value or str(a) == str(value)), None)
        if match is None:
            raise ParamError(f"{param.name}: {value!r} is not one of {allowed}")
        value = match
        if isinstance(value, str):
            return json.dumps(value)
        return format_number(value)
    if kind == "bool":
        if isinstance(value, str) and value.lower() in ("true", "false"):
            value = value.lower() == "true"
        if not isinstance(value, bool):
            raise ParamError(f"{param.name}: expected true or false, got {value!r}")
        return "true" if value else "false"
    if kind == "text":
        if not isinstance(value, str):
            raise ParamError(f"{param.name}: expected text, got {value!r}")
        if param.max_length is not None and len(value) > param.max_length:
            raise ParamError(f"{param.name}: text is longer than {param.max_length} characters")
        if "\n" in value or "\r" in value:
            raise ParamError(f"{param.name}: text must be a single line")
        return json.dumps(value, ensure_ascii=False)
    if kind == "color":
        if not isinstance(value, str) or not COLOR_RE.match(value):
            raise ParamError(f"{param.name}: expected a color like \"#C12E1F\", got {value!r}")
        return json.dumps(value.upper())
    if kind == "vector":
        if not isinstance(value, list) or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value):
            raise ParamError(f"{param.name}: expected a list of numbers, got {value!r}")
        return "[" + ", ".join(format_number(v) for v in value) + "]"
    # number / slider
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError as exc:
            raise ParamError(f"{param.name}: expected a number, got {value!r}") from exc
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ParamError(f"{param.name}: expected a number, got {value!r}")
    if kind == "slider":
        lo, hi = param.min, param.max
        if lo is not None and hi is not None and not (lo - 1e-9 <= value <= hi + 1e-9):
            raise ParamError(f"{param.name}: {format_number(value)} is outside its range [{format_number(lo)}:{format_number(hi)}]")
    return format_number(value)


def apply_values(source: str, values: dict | None) -> str:
    """Return the source with each named parameter's value replaced in place.

    Comments, labels and ranges are kept, so the result is still a Customizer
    file that MakerWorld and OpenSCAD can open with these values as defaults.
    """
    if not values:
        return source
    by_name = {p.name: p for p in parse(source)}
    unknown = [k for k in values if k not in by_name]
    if unknown:
        known = ", ".join(by_name) or "(none)"
        raise ParamError(f"Unknown parameter(s): {', '.join(unknown)}. This model's parameters are: {known}")
    lines = source.split("\n")
    for name, value in values.items():
        param = by_name[name]
        encoded = _encode(param, value)
        idx = param.line - 1
        m = ASSIGN_RE.match(lines[idx])
        assert m, "parse() and apply_values() disagree about an assignment line"
        lines[idx] = f"{m.group(1)}{m.group(2)}{m.group(3)}{encoded}{m.group(5)}{m.group(6)}"
    return "\n".join(lines)
