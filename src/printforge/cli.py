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


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv

    if not argv or argv[0] == "serve":
        _run_serve()
        return

    command = argv[0]
    rest = argv[1:]

    if command in ("-V", "--version"):
        _run_version()
        return
    if command == "doctor":
        sys.exit(_run_doctor(rest))
    if command == "setup":
        sys.exit(_run_setup(rest))
    if command in ("-h", "--help"):
        print(
            "usage: printforge [serve|doctor|setup] [options]\n"
            "\n"
            "  (no command) or serve   run the MCP server over stdio\n"
            "  doctor [--json]         report on the PrintForge environment\n"
            "  setup [--yes] [--dry-run] [--local PATH]\n"
            "                          interactive setup wizard\n"
            "  --version               print the version\n"
        )
        return

    print(f"unknown command: {command}", file=sys.stderr)
    sys.exit(2)


if __name__ == "__main__":
    main()
