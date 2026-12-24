#!/usr/bin/env bash
# Put the page and its current data on GitHub Pages (branch gh-pages).
# The branch always holds ONE commit, replaced each time: what people said on the air stays public for as long as
# the feed keeps it (7 days) and does not pile up in the git history.
set -euo pipefail
cd "$(dirname "$0")/.."
REMOTE=$(git remote get-url origin)
SITE=$(mktemp -d "${TMPDIR:-/tmp}/aoslos-site.XXXXXX")
trap 'rm -rf "$SITE"' EXIT
cp -r web/. "$SITE/"
# receiverbook.de states no terms of reuse, so its list is not published until its operator agrees
rm -f "$SITE/data/receivers.json" "$SITE"/data/*.incomplete.json "$SITE"/data/*.tmp
touch "$SITE/.nojekyll"
python3 - "$SITE" <<'P'
import json, pathlib, sys
site = pathlib.Path(sys.argv[1])
for f in site.rglob("*.json"):
    json.loads(f.read_text())                       # never publish a broken file
d = site / "data"
assert len(json.loads((d / "snapshot.json").read_text())["satellites"]) > 1000
bad = [f for f in site.rglob("*") if f.is_file() and f.suffix not in {".html", ".js", ".json", ".md", ".css", ".txt", ".png", ".jpg", ""} and f.name != ".nojekyll"]
assert not bad, bad
P
git -C "$SITE" init -q -b gh-pages
git -C "$SITE" add -A
git -C "$SITE" -c user.name="$(git config user.name)" -c user.email="$(git config user.email)" commit -q -m "Site of $(date -u +%Y-%m-%dT%H:%MZ), source $(git rev-parse --short HEAD)"
git -C "$SITE" push -q --force "$REMOTE" gh-pages
echo "published: $(du -sh --exclude=.git "$SITE" | cut -f1)"
