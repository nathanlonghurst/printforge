#!/bin/sh
# PrintForge installer for macOS and Linux.
#
#   curl -LsSf https://nathanlonghurst.github.io/printforge/install.sh | sh
#
# Installs what PrintForge needs (uv, OpenSCAD, and cloudflared if you use
# ChatGPT), connects it to Claude Desktop, and on request puts a
# "PrintForge for ChatGPT" launcher on your Desktop. Asks before each install.
#
# Non-interactive: PRINTFORGE_YES=1 (accept defaults), PRINTFORGE_CHATGPT=1|0.
# Testing: PRINTFORGE_FROM=<path or spec> installs that instead of PyPI's printforge.
set -eu

BOLD=$(printf '\033[1m'); DIM=$(printf '\033[2m'); GREEN=$(printf '\033[32m'); RESET=$(printf '\033[0m')
step() { printf '\n%s==> %s%s\n' "$BOLD" "$*" "$RESET"; }
ok() { printf '%s✓%s %s\n' "$GREEN" "$RESET" "$*"; }
say() { printf '%s\n' "$*"; }

# ask "Question" y|n  -> exit status 0 for yes
ask() {
  default=$2
  if [ "${PRINTFORGE_YES:-}" = 1 ] || [ ! -r /dev/tty ]; then
    [ "$default" = y ]
    return
  fi
  if [ "$default" = y ]; then hint="Y/n"; else hint="y/N"; fi
  printf '%s [%s] ' "$1" "$hint"
  read -r reply </dev/tty || reply=""
  case "$reply" in
    "") [ "$default" = y ] ;;
    [Yy]*) return 0 ;;
    *) return 1 ;;
  esac
}

# Run a command with the keyboard attached (curl | sh leaves stdin on the pipe).
with_tty() {
  if [ -r /dev/tty ] && [ "${PRINTFORGE_YES:-}" != 1 ]; then "$@" </dev/tty; else "$@"; fi
}

OS=$(uname -s)
say "${BOLD}PrintForge installer${RESET}"
say "${DIM}Lets Claude (and ChatGPT) design 3D-printable models on this computer.${RESET}"

# ---------------------------------------------------------------- uv
step "1/4  uv (runs PrintForge)"
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
if command -v uvx >/dev/null 2>&1; then
  ok "uv is already installed"
else
  say "Installing uv from astral.sh..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
  command -v uvx >/dev/null 2>&1 || { say "uv did not install. See https://docs.astral.sh/uv/"; exit 1; }
  ok "uv installed"
fi
UVX=$(command -v uvx)

# ---------------------------------------------------------------- OpenSCAD
step "2/4  OpenSCAD (builds the 3D models)"
have_openscad() {
  command -v openscad >/dev/null 2>&1 && return 0
  [ "$OS" = Darwin ] && ls -d /Applications/OpenSCAD*.app "$HOME"/Applications/OpenSCAD*.app >/dev/null 2>&1 && return 0
  return 1
}
if have_openscad; then
  ok "OpenSCAD is already installed"
elif [ "$OS" = Darwin ]; then
  if ! command -v brew >/dev/null 2>&1; then
    for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)"; done
  fi
  if ! command -v brew >/dev/null 2>&1; then
    say "OpenSCAD is installed with Homebrew, the standard Mac package manager."
    if ask "Install Homebrew now? (it will ask for your Mac password)" y; then
      with_tty /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
      for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)"; done
    fi
  fi
  if command -v brew >/dev/null 2>&1; then
    say "Installing OpenSCAD..."
    brew install --cask openscad@snapshot
    ok "OpenSCAD installed"
  else
    say "Skipped. Install OpenSCAD from https://openscad.org/downloads.html later."
  fi
else
  cmd=""
  if command -v apt-get >/dev/null 2>&1; then cmd="sudo apt-get update && sudo apt-get install -y openscad xvfb"
  elif command -v dnf >/dev/null 2>&1; then cmd="sudo dnf install -y openscad"
  elif command -v pacman >/dev/null 2>&1; then cmd="sudo pacman -S --noconfirm openscad"
  fi
  if [ -n "$cmd" ] && ask "Install OpenSCAD with: $cmd ?" y; then
    with_tty sh -c "$cmd"
    ok "OpenSCAD installed"
  else
    say "Install OpenSCAD from https://openscad.org/downloads.html, then run this again."
  fi
fi

# ---------------------------------------------------------------- ChatGPT
step "3/4  ChatGPT / claude.ai in the browser (optional)"
say "Claude Desktop works without this. ChatGPT and claude.ai on the web need a"
say "free Cloudflare tunnel (cloudflared) and a launcher you start when you use them."
want_chatgpt=n
case "${PRINTFORGE_CHATGPT:-}" in
  1) want_chatgpt=y ;;
  0) want_chatgpt=n ;;
  *) ask "Set up PrintForge for ChatGPT / claude.ai too?" n && want_chatgpt=y ;;
esac
if [ "$want_chatgpt" = y ]; then
  if command -v cloudflared >/dev/null 2>&1; then
    ok "cloudflared is already installed"
  elif command -v brew >/dev/null 2>&1; then
    brew install cloudflared
    ok "cloudflared installed"
  else
    say "Install cloudflared: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/"
  fi
  desktop="$HOME/Desktop"
  [ -d "$desktop" ] || desktop="$HOME"
  if [ "$OS" = Darwin ]; then
    launcher="$desktop/PrintForge for ChatGPT.command"
  else
    launcher="$desktop/printforge-for-chatgpt.sh"
  fi
  cat >"$launcher" <<EOF
#!/bin/sh
# Starts PrintForge for ChatGPT / claude.ai. Keep this window open while you use it.
export PATH="/opt/homebrew/bin:/usr/local/bin:\$HOME/.local/bin:\$PATH"
exec "$UVX" ${PRINTFORGE_FROM:+--from "$PRINTFORGE_FROM" }printforge --http --tunnel
EOF
  chmod +x "$launcher"
  ok "Added launcher: $launcher"
else
  say "Skipped."
fi

# ---------------------------------------------------------------- Claude
step "4/4  Connect to Claude Desktop"
if [ -n "${PRINTFORGE_FROM:-}" ]; then
  "$UVX" --from "$PRINTFORGE_FROM" printforge setup --yes
else
  "$UVX" printforge setup --yes
fi

# ---------------------------------------------------------------- done
printf '\n%s%s%s\n' "$BOLD" "All done." "$RESET"
say ""
say "Claude Desktop:  quit it completely (Cmd+Q) and open it again, then ask:"
say "                 \"Use PrintForge to design a wall hook for a 20 mm rail.\""
if [ "$want_chatgpt" = y ]; then
  say ""
  say "ChatGPT:         double-click \"$(basename "$launcher")\" on your Desktop,"
  say "                 wait for the link (it is copied for you), then add it in ChatGPT."
  say "                 Steps: https://nathanlonghurst.github.io/printforge/#chatgpt"
fi
say ""
