#!/usr/bin/env bash
# Build dist/printforge-<version>.zip: the source tree (via `git archive`, so
# it's exactly what's committed - no local cruft) plus README.md and
# INSTALL-FOR-AGENTS.md at the top level for convenience. Run from the repo
# root. Also verifies the git tag (if any, e.g. in CI on a `vX.Y.Z` push)
# matches the version in pyproject.toml.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

VERSION="$(python3 -c "
import tomllib
with open('pyproject.toml', 'rb') as f:
    print(tomllib.load(f)['project']['version'])
")"

if [ -n "${GITHUB_REF_NAME:-}" ] && [[ "${GITHUB_REF_NAME}" == v* ]]; then
    TAG_VERSION="${GITHUB_REF_NAME#v}"
    if [ "$TAG_VERSION" != "$VERSION" ]; then
        echo "error: tag version ($TAG_VERSION) does not match pyproject.toml version ($VERSION)" >&2
        exit 1
    fi
fi

NAME="printforge-${VERSION}"
mkdir -p dist
WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT

mkdir -p "$WORKDIR/$NAME"
if git rev-parse HEAD >/dev/null 2>&1; then
    git archive HEAD | tar -x -C "$WORKDIR/$NAME"
else
    # No commits yet (e.g. local testing before the first commit). Fall back
    # to the working tree, respecting .gitignore.
    echo "warning: no git commits found; archiving the working tree instead of HEAD" >&2
    git ls-files --cached --others --exclude-standard -z | tar --null -T - -cf - | tar -x -C "$WORKDIR/$NAME"
fi

# Make sure the docs an installer needs are easy to find even if the archive
# layout changes later.
cp README.md "$WORKDIR/$NAME/README.md"
cp INSTALL-FOR-AGENTS.md "$WORKDIR/$NAME/INSTALL-FOR-AGENTS.md"

ZIP_PATH="dist/${NAME}.zip"
rm -f "$ZIP_PATH"
(cd "$WORKDIR" && zip -rq "$OLDPWD/$ZIP_PATH" "$NAME")

echo "Built $ZIP_PATH"
