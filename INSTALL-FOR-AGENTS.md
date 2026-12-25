# Installing PrintForge (for AI coding agents)

This file is for an AI coding agent (Claude Code, Codex, or similar) acting
on behalf of a human user, to install PrintForge — an MCP server that lets an
AI app design and export OpenSCAD 3D print files — for that user.

**Rule: ask the user before installing system software.** Installing
OpenSCAD, Homebrew, or `uv` changes the user's machine. Tell them what you're
about to run and why, and get a yes, before running it. Everything else here
(checking versions, writing MCP config files) is low-risk and you can do it
directly, but still tell the user what you did.

## 1. Detect the OS

```
uname -s      # Darwin = macOS, Linux = Linux
```

On Windows you are likely running in PowerShell or WSL; check `$env:OS` or
treat WSL as Linux.

## 2. Check for OpenSCAD, install if missing

Check first:

```
openscad --version
```

If that fails, ask the user, then install with the command for their OS:

- **macOS:** `brew install --cask openscad@snapshot`
  (Important: the stable `openscad` cask is disabled in Homebrew since
  2026-09-01 and will fail Gatekeeper — always use `openscad@snapshot`, never
  plain `openscad`.) If Homebrew itself is missing, point the user at
  <https://openscad.org/downloads.html> or offer to install Homebrew from
  <https://brew.sh> first (ask before running its installer).
- **Windows:** `winget install OpenSCAD.OpenSCAD.Nightly` (much faster than the 2021 stable version)
- **Linux (Debian/Ubuntu):** `sudo apt-get update && sudo apt-get install -y openscad`
- **Linux (Fedora):** `sudo dnf install -y openscad`
- **Linux (Arch):** `sudo pacman -S --noconfirm openscad`
- Any OS, fallback: direct download from <https://openscad.org/downloads.html>

Re-check `openscad --version` after installing.

## 3. Check for `uv`, install if missing

```
uv --version
```

If missing, the official installer (ask the user first):

- **macOS/Linux:** `curl -LsSf https://astral.sh/uv/install.sh | sh`
- **Windows (PowerShell):** `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`

If the user would rather not install `uv`, PrintForge also works with plain
Python 3.11+ and `pip install printforge`, but `uvx` is the easiest path and
is what the rest of this guide uses.

## 4. Run doctor and interpret it

```
uvx printforge doctor --json
```

This prints a JSON object. Key fields:

- `"ok"`: `true` means everything needed to run PrintForge works. `false`
  means something below needs fixing before continuing.
- `"openscad"."found"`: `false` means go back to step 2.
- `"openscad"."manifold"`: `false` is fine (older OpenSCAD, just slower
  builds), not an error.
- `"test_build"."ok"` / `"test_png"."ok"`: a real build/render was tried. If
  `test_png` failed and `"platform"` is `"Linux"`, check for an
  `"hint"` field — it will mention `xvfb`; install it
  (`sudo apt-get install -y xvfb`, ask first) if there's no display.
- `"ai_apps"`: which config files for Claude Desktop / Cursor already exist
  and whether they already have a `printforge` entry.

If `"ok"` is `false` for a reason you can't fix (e.g. the user declined an
install), stop and explain what's missing instead of guessing further.

## 5. Configure the AI app

Preferred: let the wizard do it.

```
uvx printforge setup --yes
```

`--yes` accepts the sensible defaults (configure whichever of Claude Desktop
/ Cursor it finds installed, use `uvx printforge` as the launcher) without
prompting. It writes a timestamped `.bak` of any config file it changes and
never deletes an existing unrelated MCP server entry.

If you'd rather edit the config yourself (e.g. the wizard isn't available or
you want finer control), the file and shape are:

- **Claude Desktop**
  - macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
  - Windows: `%APPDATA%\Claude\claude_desktop_config.json`
  - Linux: `~/.config/Claude/claude_desktop_config.json`

  Merge this into the existing JSON (create the file/parent folders if
  missing; **preserve any other keys and any other `mcpServers` entries**):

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

- **Claude Code:**

  ```
  claude mcp add --scope user printforge -- uvx printforge
  ```

- **Cursor:** same JSON shape as Claude Desktop, merged into
  `~/.cursor/mcp.json` (only if `~/.cursor` exists, i.e. Cursor is installed).

If `uvx` is not available for some reason, use the absolute path to the
`printforge` executable (`which printforge` / `where printforge`) as
`"command"` with empty `"args"`, or install from a local checkout with
`{"command": "uv", "args": ["--directory", "<absolute path>", "run", "printforge"]}`.

## 6. Tell the user to restart Claude Desktop

Claude Desktop only reads its config file on launch. Tell the user: "Quit
Claude Desktop completely and reopen it" (closing the window is not enough
on most platforms). Claude Code and Cursor pick up new MCP servers without a
restart in most cases, but a restart never hurts.

## 7. Verify

Ask the user to try it, or verify yourself if you have access to the same
machine:

> "Use PrintForge to design a wall hook for a 20 mm rail."

If it doesn't show up as a tool, re-run `uvx printforge doctor --json` and
check `"ai_apps"` for the app you configured — `"has_printforge": true`
confirms the config was written; if the AI app still doesn't see it, the
app likely needs that full restart from step 6.
