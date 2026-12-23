# Interpreters: what we can read (23 Dec 2026)

Makes the guiding requirement visible: every mode of an active transmitter maps to a kind of data and an
interpreter, and the gaps are shown.

| File | What |
|---|---|
| `tests/interpreters/build.py` | source of the mode table, the explanations and the rules; writes the JSON |
| `web/data/interpreters.json` | generated (22 kB, safe to publish): kinds, 50 modes with counts, rules |
| `web/modules/interpreters.js` | satellite-panel section, "Interpreters" matrix, "Highlight by data" filter |
| `tests/interpreters/` | 6 Python tests, browser check `page.js` |

## Run

```
python3 tests/interpreters/build.py       # after every new snapshot, or when an interpreter changes
```

Standard library only, no venv. The page needs no build step.

## How a transmitter is classified

The mode alone is not enough: SatNOGS DB lists 1,056 active transmitters as `FM`, most of them S- or
X-band downlinks. So the first matching rule on the description wins, else the mode's default. FM, FMN and
USB count as voice only when the description says voice, repeater, crew, transponder and the like; otherwise
they are `unknown` (or telemetry, image, navigation, Morse when the description says so).

"Built" per transmitter means:

| Kind | Condition |
|---|---|
| voice | FM, FMN or USB, downlink in the 10 m, 6 m, 2 m or 70 cm amateur band (`comms.speech`) |
| Morse | CW, or FM/FMN described as CW, below 1 GHz (`comms.morse`) |
| packet text | a mode assumed to arrive as data frames, or FM (`comms.packets`) |
| telemetry | a frame mode **and** SatNOGS DB lists a decoder for the satellite (`interp/telemetry.py`) |
| image | SSTV (not Robot 72), or LRPT on a satellite named METEOR (`interp/images.py`) |
| navigation, unknown | never (`nav.js` uses ground feeds, not satellite signals) |

A mode is "built" when at least one of its transmitters is.

Cospas-Sarsat / MEOSAR relay downlinks are set to `unknown`, no interpreter, on purpose.

## Result on the snapshot of 2026-12-22

2,871 active transmitters, 1,596 satellites, 50 modes (including "not given").
**384 transmitters (13%) have an interpreter**; 32 modes have nothing covered.

| Kind | Active transmitters |
|---|---|
| telemetry | 1,633 |
| unknown | 861 |
| Morse | 170 |
| image | 82 |
| packet text | 67 |
| voice | 45 |
| navigation | 13 |

## Tests (run 23 Dec 2026)

```
python3 -m unittest discover -s tests/interpreters -v     -> Ran 6 tests, OK
NODE_PATH=<dir with puppeteer-core> node tests/interpreters/page.js   -> all checks ok
```

The Python tests include: the JavaScript classification equals the Python one on every transmitter in the
snapshot. The page test covers the ISS panel (opened by deep link), highlight on and off with exact
restore, the matrix order and gaps, escaping of hostile text, and no request to SatNOGS. Screenshots:
`~/aoslos-shots/interpreters-*.png`.

## Limits

- The kind of data is inferred from two free-text catalogue fields. Nothing was checked against signals.
  Some FM entries called "telemetry" may be placeholders; "Mode V/U FM" without a voice word is counted as unknown,
  so voice is probably undercounted.
- "Built" says code for that kind of signal exists. It does not say the signal was
  ever received or read. The telemetry module has processed only the fixture satellites.
- Which modes reach us as data frames (`frames` in the JSON) is an assumption from general knowledge of the
  SatNOGS demodulators, not verified.
- The one-line mode explanations were written by the builder, without a source; a radio amateur should read them.
- The interpreter conditions are written by hand. When another module gains or loses an ability, `build.py`
  (and `classify` in the JS for a new kind of condition) must be changed.
- While the highlight is on, satellites not in the chosen kind are dimmed, not hidden; app filters still apply.

Run `python3 tests/interpreters/build.py` after every `ingest/snapshot.py`.
