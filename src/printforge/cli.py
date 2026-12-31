"""`printforge` command.

With no arguments (or `serve`) it runs the MCP server over stdio - that is the
path AI apps use, and stdout IS the MCP channel there, so nothing on that path
may print anything. `setup` and `doctor` are separate, interactive/report
commands and may print freely.
"""

import argparse
import sys


def _run_serve() -> None:
    from .server import run

    run()


def _run_http(argv: list[str]) -> None:
    from .http_server import run

    parser = argparse.ArgumentParser(
        prog="printforge --http",
        description="Serve PrintForge over HTTP for ChatGPT / claude.ai custom connectors.",
    )
    parser.add_argument("--http", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--tunnel", action="store_true", help="get a public https URL via a Cloudflare quick tunnel")
    parser.add_argument("--port", type=int, default=8790, help="local port (default 8790)")
    parser.add_argument("--host", default="127.0.0.1", help="interface to bind (default 127.0.0.1)")
    args = parser.parse_args(argv)
    run(host=args.host, port=args.port, tunnel=args.tunnel)


def _run_version() -> None:
    from . import __version__

    print(__version__)


def _run_doctor(argv: list[str]) -> int:
    from .setup_wizard import run_doctor

    parser = argparse.ArgumentParser(prog="printforge doctor", description="Report on the PrintForge environment.")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)
    return run_doctor(as_json=args.json)


def _run_setup(argv: list[str]) -> int:
    from .setup_wizard import run_setup

    parser = argparse.ArgumentParser(prog="printforge setup", description="Interactive setup wizard.")
    parser.add_argument("--yes", action="store_true", help="accept defaults non-interactively")
    parser.add_argument("--dry-run", action="store_true", help="only print what would be done")
    parser.add_argument("--local", metavar="PATH", default=None, help="point AI apps at a source checkout instead of uvx")
    args = parser.parse_args(argv)
    return run_setup(assume_yes=args.yes, dry_run=args.dry_run, local=args.local)


def _run_uninstall(argv: list[str]) -> int:
    from .setup_wizard import run_uninstall

    parser = argparse.ArgumentParser(prog="printforge uninstall", description="Remove PrintForge from AI app configs.")
    parser.add_argument("--dry-run", action="store_true", help="only print what would be removed")
    args = parser.parse_args(argv)
    return run_uninstall(dry_run=args.dry_run)


def _run_library(argv: list[str]) -> int:
    from . import viewer

    parser = argparse.ArgumentParser(prog="printforge library", description="Open your saved prints in the browser.")
    parser.add_argument("--no-browser", action="store_true", help="only print the address")
    args = parser.parse_args(argv)
    url = viewer.open_library(open_browser=not args.no_browser)
    print(f"Your prints: {url}\nLeave this window open while you use the page. Press Ctrl+C to stop.", flush=True)
    try:
        viewer.wait()
    except KeyboardInterrupt:
        print()
    return 0


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv

    if not argv or argv[0] in ("serve", "library") or "--http" in argv:
        from . import update

        update.maybe_hand_off(argv)  # newer version on PyPI? run that one instead

    if argv and argv[0] == "serve":
        argv = argv[1:]
    if not argv:
        _run_serve()
        return
    if "--http" in argv:
        _run_http(argv)
        return

    command = argv[0]
    rest = argv[1:]

    if command in ("-V", "--version"):
        _run_version()
        return
    if command == "library":
        sys.exit(_run_library(rest))
    if command == "doctor":
        sys.exit(_run_doctor(rest))
    if command == "setup":
        sys.exit(_run_setup(rest))
    if command == "uninstall":
        sys.exit(_run_uninstall(rest))
    if command in ("-h", "--help"):
        print(
            "usage: printforge [serve|library|doctor|setup] [options]\n"
            "\n"
            "  (no command) or serve   run the MCP server over stdio\n"
            "  --http [--tunnel] [--port N]\n"
            "                          serve over HTTP for ChatGPT / claude.ai;\n"
            "                          --tunnel prints a public https URL\n"
            "  library                 open your saved prints in the browser\n"
            "  doctor [--json]         report on the PrintForge environment\n"
            "  setup [--yes] [--dry-run] [--local PATH]\n"
            "                          interactive setup wizard\n"
            "  uninstall [--dry-run]   remove PrintForge from AI app configs\n"
            "  --version               print the version\n"
        )
        return

    print(f"unknown command: {command}", file=sys.stderr)
    sys.exit(2)


if __name__ == "__main__":
    main()
