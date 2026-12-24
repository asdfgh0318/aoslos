#!/usr/bin/env python3
"""Take expired and removed messages out of a site folder:  tools/expire.py SITE_DIR   -> prints how many were dropped.

Runs before every publish and, every six hours, in the GitHub workflow that serves the page, so the 7-day limit holds
when nobody updates anything. Standard library only."""
import json, sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from comms.pipeline import recent_only, removed, without_removed

n = 0
for name in ("comms.json", "comms.sample.json"):
    p = Path(sys.argv[1]) / "data" / name
    if not p.exists():
        continue
    d = json.loads(p.read_text())
    keep = without_removed(recent_only(d["events"], datetime.now(timezone.utc)), removed())
    if len(keep) != len(d["events"]):
        n += len(d["events"]) - len(keep)
        d["events"] = keep
        p.write_text(json.dumps(d, ensure_ascii=False))
print(n)
