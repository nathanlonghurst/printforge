"""Small lexical helpers shared by the rule checker and the parameter parser."""


def strip_code(source: str) -> tuple[str, list[tuple[int, int]]]:
    """Blank out comments and string literals, preserving offsets.

    Returns the blanked source plus the spans that held string literals.
    Offsets are preserved so callers can still report accurate line numbers.
    """
    out = list(source)
    spans: list[tuple[int, int]] = []
    i, n = 0, len(source)
    state = "code"
    start = 0

    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""

        if state == "code":
            if ch == "/" and nxt == "/":
                state, start = "line", i
                i += 2
                continue
            if ch == "/" and nxt == "*":
                state, start = "block", i
                i += 2
                continue
            if ch == '"':
                state, start = "string", i
                i += 1
                continue
            i += 1
            continue

        if state == "line":
            if ch == "\n":
                for j in range(start, i):
                    out[j] = " "
                state = "code"
            i += 1
            continue

        if state == "block":
            if ch == "*" and nxt == "/":
                for j in range(start, i + 2):
                    if out[j] != "\n":
                        out[j] = " "
                state = "code"
                i += 2
                continue
            i += 1
            continue

        # state == "string"
        if ch == "\\":
            i += 2
            continue
        if ch == '"':
            for j in range(start, i + 1):
                out[j] = " "
            spans.append((start, i + 1))
            state = "code"
            i += 1
            continue
        i += 1

    if state in ("line", "block", "string"):
        for j in range(start, n):
            if out[j] != "\n":
                out[j] = " "
        if state == "string":
            spans.append((start, n))

    return "".join(out), spans


def line_of(source: str, offset: int) -> int:
    return source.count("\n", 0, offset) + 1


def brace_depths(stripped: str) -> list[int]:
    """Brace depth at the start of each line (index 0 = line 1)."""
    depths = [0]
    depth = 0
    for ch in stripped:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        elif ch == "\n":
            depths.append(depth)
    return depths
