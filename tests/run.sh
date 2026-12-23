#!/usr/bin/env bash
# Run every test under tests/ and print a summary.
#   tests/run.sh                 everything
#   tests/run.sh page morse      only paths containing one of these words
#   SKIP_BROWSER=1 tests/run.sh  no browser tests
# Environment: NODE_PATH (directory with puppeteer-core), TEST_TIMEOUT (seconds per item, default 900),
# TEST_LOGS (where to keep the logs; default a new temporary directory). See tests/README.md.
set -u
cd "$(dirname "$0")/.." || exit 2
ROOT=$PWD
TIMEOUT=${TEST_TIMEOUT:-900}
LOGS=${TEST_LOGS:-$(mktemp -d "${TMPDIR:-/tmp}/aoslos-tests.XXXXXX")}
mkdir -p "$LOGS" "$HOME/aoslos-shots"
SERVER_PID=
trap '[ -n "$SERVER_PID" ] && kill "$SERVER_PID" 2>/dev/null' EXIT

wanted() { # path
  [ "${#FILTERS[@]}" -eq 0 ] && return 0
  local f; for f in "${FILTERS[@]}"; do [[ $1 == *"$f"* ]] && return 0; done
  return 1
}
FILTERS=("$@")

have_puppeteer=0
command -v node >/dev/null && node -e "require.resolve('puppeteer-core')" 2>/dev/null && have_puppeteer=1

ensure_server() { # the page tests expect web/ on 127.0.0.1:8765
  curl -sf -o /dev/null --max-time 5 http://127.0.0.1:8765/ && return 0
  [ -n "$SERVER_PID" ] && return 0
  python3 -m http.server 8765 --bind 127.0.0.1 --directory "$ROOT/web" >"$LOGS/http.server.log" 2>&1 &
  SERVER_PID=$!
  sleep 1
}

PASS=(); FAIL=(); SKIP=()
run() { # name command...
  local name=$1; shift
  local log=$LOGS/${name//\//_}.log t0=$SECONDS rc
  printf '%-44s ' "$name"
  timeout "$TIMEOUT" "$@" >"$log" 2>&1
  rc=$?
  # A test that only prints page errors still fails here.
  if [ $rc -eq 0 ] && grep -q '^page errors: \["' "$log"; then rc=1; fi
  local last; last=$(grep -v '^[[:space:]]*$' "$log" | tail -1 | cut -c1-90)
  if [ $rc -eq 0 ]; then PASS+=("$name"); echo "ok    $((SECONDS - t0))s  $last"
  elif [ $rc -eq 124 ]; then FAIL+=("$name (timeout ${TIMEOUT}s)"); echo "TIMEOUT"
  else FAIL+=("$name"); echo "FAIL  $((SECONDS - t0))s  (exit $rc)  $last"; fi
}

# Python: one run per directory, with .venvs/<directory name> if it exists.
while IFS= read -r dir; do
  wanted "$dir" || continue
  py=.venvs/${dir##*/}/bin/python
  [ -x "$py" ] || py=python3
  if "$py" -c 'import pytest' 2>/dev/null; then run "$dir" "$py" -m pytest -q -p no:cacheprovider "$dir"
  else run "$dir" "$py" -m unittest discover -s "$dir"; fi
done < <(find tests -name 'test_*.py' -not -path '*/node_modules/*' -printf '%h\n' | sort -u)

# JavaScript: every *.js under tests/ except helpers, whose names start with "_".
while IFS= read -r file; do
  wanted "$file" || continue
  if grep -q "puppeteer-core')" "$file" || grep -q "require('./_lib')" "$file"; then
    if [ "${SKIP_BROWSER:-0}" = 1 ]; then SKIP+=("$file (SKIP_BROWSER)"); continue; fi
    if [ $have_puppeteer = 0 ]; then SKIP+=("$file (puppeteer-core not found; set NODE_PATH)"); continue; fi
    ensure_server
  fi
  run "$file" node "$file"
done < <(find tests -name '*.js' -not -name '_*' -not -path '*/node_modules/*' | sort)

echo
echo "passed ${#PASS[@]}, failed ${#FAIL[@]}, skipped ${#SKIP[@]}    logs: $LOGS"
for s in "${SKIP[@]}"; do echo "  skipped: $s"; done
for f in "${FAIL[@]}"; do echo "  failed:  $f"; done
[ $((${#PASS[@]} + ${#FAIL[@]} + ${#SKIP[@]})) -eq 0 ] && { echo "no tests matched"; exit 2; }
[ ${#PASS[@]} -eq 0 ] && [ ${#FAIL[@]} -eq 0 ] && { echo "everything was skipped"; exit 2; }
[ ${#FAIL[@]} -eq 0 ]
