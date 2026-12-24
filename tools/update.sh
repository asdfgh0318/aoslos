#!/usr/bin/env bash
# One round: catalogue, radiosondes, aircraft and ships, new recordings, interpretation, feed. At most once an hour. See docs/pipeline.md.
set -u
cd "$(dirname "$0")/.." || exit 2
exec 9>data/update.lock
flock -n 9 || { echo "another round is still running"; exit 0; }
python3 ingest/snapshot.py && python3 tests/interpreters/build.py
.venvs/nav/bin/python ingest/nav.py
python3 -m comms.fetch
python3 -m comms.pipeline --index data/recordings/index.json --fetch-frames 40 && python3 -m comms.pipeline --public web/data/comms.sample.json
[ "${1:-}" = publish ] && tools/publish.sh
