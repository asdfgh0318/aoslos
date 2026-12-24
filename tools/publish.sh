#!/usr/bin/env bash
# Publish the page and its current data at https://asdfgh0318.github.io/aoslos/
# The site is one file attached to the release "site", replaced each time; the workflow pages.yml serves it.
# It never goes through git: commits stay downloadable on GitHub after they are replaced, and what people said must not.
set -euo pipefail
cd "$(dirname "$0")/.."
REPO=asdfgh0318/aoslos
WORK=$(mktemp -d "${TMPDIR:-/tmp}/aoslos-site.XXXXXX")
trap 'rm -rf "$WORK"' EXIT
SITE=$WORK/site
cp -r web "$SITE"
# receiverbook.de states no terms of reuse, so its list is not published until its operator agrees
rm -f "$SITE/data/receivers.json" "$SITE"/data/*.incomplete.json "$SITE"/data/*.tmp
echo "expired or removed: $(python3 tools/expire.py "$SITE")"
python3 - "$SITE" <<'P'
import json, pathlib, re, sys
site = pathlib.Path(sys.argv[1])
for f in site.rglob("*.json"):
    json.loads(f.read_text())                       # never publish a broken file
snap = json.loads((site / "data" / "snapshot.json").read_text())
assert len(snap["satellites"]) > 1000 and not any("desc" in g for g in snap["stations"])
for f in (site / "data").glob("*.json"):
    found = re.search(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", f.read_text())
    assert not found, f"an e-mail address in {f.name}"
allowed = {".html", ".js", ".json", ".md", ".css", ".txt", ".png", ".jpg", ""}
assert not [f for f in site.rglob("*") if f.is_file() and f.suffix not in allowed]
P
tar -C "$WORK" -czf "$WORK/site.tar.gz" site
gh release view site -R $REPO >/dev/null 2>&1 || gh release create site -R $REPO --prerelease --title "Current site" --notes "The page as it is now. Replaced at every update; nothing older is kept."
gh release upload site "$WORK/site.tar.gz" -R $REPO --clobber
gh workflow run pages.yml -R $REPO
echo "published: $(du -sh "$SITE" | cut -f1)"
