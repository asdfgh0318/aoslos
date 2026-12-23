# Tests

    tests/run.sh                  # everything, with a summary (about half an hour: Morse, speech and the browser tests are slow)
    tests/run.sh page             # only paths that contain "page"
    SKIP_BROWSER=1 tests/run.sh   # no browser tests

What `run.sh` picks up:

- every directory with `test_*.py`: run with `.venvs/<directory name>/bin/python` if it exists, else
  `python3`; pytest if that Python has it, otherwise unittest;
- every `*.js` whose name does not start with `_`: exit code 0 is a pass. Scripts that load
  `puppeteer-core` are browser tests.

So a helper or tool script must start with `_` (JavaScript) or not with `test_` (Python).

Browser tests need:

- `NODE_PATH` pointing at a directory with `puppeteer-core` (for example
  `npm install --prefix /some/dir puppeteer-core`, then `NODE_PATH=/some/dir/node_modules`);
  without it they are reported as skipped;
- Chromium at `/snap/bin/chromium` (`CHROMIUM=` overrides it for `tests/page/` only);
- `web/` served on `127.0.0.1:8765`; `run.sh` starts a server itself if nothing answers there;
- `web/data/snapshot.json` (`python3 ingest/snapshot.py`), and for the receiver checks
  `web/data/receivers.json`;
- network access: the page loads CesiumJS from a CDN and map tiles from EOX and NASA.

Screenshots go to `~/aoslos-shots/`. Logs go to a new directory under `$TMPDIR` (printed at the end),
or to `TEST_LOGS`. `TEST_TIMEOUT` is per item, in seconds (default 900).

Tests that depend on recordings under `data/` (not in git) skip or fail on a fresh clone; see each
module's file in `docs/`.
