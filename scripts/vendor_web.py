#!/usr/bin/env python3
"""Fetch the viewer's third-party files (three.js, Geist fonts) into
src/printforge/web/vendor/, from pinned npm package versions.

The files are committed and ship inside the printforge package, so people who
*use* PrintForge never download anything at runtime. This script is for
maintainers: it makes the vendored files reproducible on any machine.

    uv run python scripts/vendor_web.py           # download + write files
    uv run python scripts/vendor_web.py --check   # verify committed files match (CI)

Each tarball is checked against the pinned sha512 integrity before anything is
extracted. To upgrade a package, change its version, set integrity to "" and
run once: the script prints the registry's integrity for you to pin.

Standard library only.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "src" / "printforge" / "web" / "vendor"
REGISTRY = "https://registry.npmjs.org"

# name -> version, sha512 integrity (as npm reports it), {path in tarball: path under vendor/}
PACKAGES: dict[str, dict] = {
    "three": {
        "version": "0.186.0",
        "integrity": "sha512-cr/fIM2ddMSVbYVgkfD4jLJv7Fh/8ZTjvo+7gQeSVGUZHxpx9FDwoL5iC7hUz/LiRA8wMbqfnb90xKfm1/HHkQ==",
        "files": {
            "package/build/three.module.js": "three/three.module.js",
            "package/build/three.core.js": "three/three.core.js",
            "package/examples/jsm/loaders/STLLoader.js": "three/STLLoader.js",
            "package/examples/jsm/controls/OrbitControls.js": "three/OrbitControls.js",
            "package/LICENSE": "three/LICENSE",
        },
    },
    "geist": {
        "version": "1.10.0",
        "integrity": "sha512-se//HRh8eqvCv5jtWppNgmtAegg9tDHEfLJJcd7uJTDD0PLNwD3HcLQISGXzksmKGEEqSOK2mAxU3foHLI1fjQ==",
        "files": {
            "package/dist/fonts/geist-sans/Geist-Regular.woff2": "geist/geist-400.woff2",
            "package/dist/fonts/geist-sans/Geist-Medium.woff2": "geist/geist-500.woff2",
            "package/dist/fonts/geist-sans/Geist-SemiBold.woff2": "geist/geist-600.woff2",
            "package/dist/fonts/geist-mono/GeistMono-Medium.woff2": "geist/geist-mono-500.woff2",
            "package/LICENSE.txt": "geist/OFL.txt",
        },
    },
}


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "printforge-vendor-script"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def _integrity(data: bytes) -> str:
    return "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()


def _fetch_package(name: str, spec: dict) -> tuple[dict[str, bytes], str, str]:
    meta = json.loads(_get(f"{REGISTRY}/{name}/{spec['version'] or 'latest'}"))
    version = meta["version"]
    tarball = _get(meta["dist"]["tarball"])
    got = _integrity(tarball)
    if got != meta["dist"]["integrity"]:
        raise SystemExit(f"{name}@{version}: tarball does not match the registry's integrity")
    if spec["integrity"] and got != spec["integrity"]:
        raise SystemExit(f"{name}@{version}: tarball does not match the pinned integrity\n  pinned {spec['integrity']}\n  got    {got}")

    out: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as tar:
        names = tar.getnames()
        for src, dest in spec["files"].items():
            if src not in names:
                hint = "\n  ".join(n for n in names if Path(n).suffix == Path(src).suffix or "LICENSE" in n.upper())
                raise SystemExit(f"{name}@{version}: {src} is not in the tarball. Similar files:\n  {hint}")
            out[dest] = tar.extractfile(src).read()
    return out, version, got


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="compare with the committed files, change nothing")
    args = parser.parse_args()

    unpinned = []
    mismatches = []
    versions = []
    for name, spec in PACKAGES.items():
        files, version, integrity = _fetch_package(name, spec)
        versions.append(f"{name}@{version} {integrity}")
        if not spec["version"] or not spec["integrity"]:
            unpinned.append(f'{name}: "version": "{version}", "integrity": "{integrity}"')
        for dest, data in files.items():
            path = VENDOR / dest
            if args.check:
                if not path.exists() or path.read_bytes() != data:
                    mismatches.append(dest)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                print(f"wrote vendor/{dest} ({len(data)} bytes)")

    record = "Fetched by scripts/vendor_web.py from registry.npmjs.org\n" + "\n".join(versions) + "\n"
    record_path = VENDOR / "VERSIONS.txt"
    if args.check:
        if not record_path.exists() or record_path.read_text() != record:
            mismatches.append("VERSIONS.txt")
    else:
        record_path.write_text(record)

    if unpinned:
        print("\nPin these in PACKAGES (scripts/vendor_web.py):\n  " + "\n  ".join(unpinned))
    if mismatches:
        print("\nThese vendored files differ from the pinned packages:\n  " + "\n  ".join(mismatches))
        print("Run `uv run python scripts/vendor_web.py` to refresh them.")
        return 1
    if unpinned:
        return 1
    print("\nvendored files match the pinned packages" if args.check else "\ndone")
    return 0


if __name__ == "__main__":
    sys.exit(main())
