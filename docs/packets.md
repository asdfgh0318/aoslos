# Packets, callsigns, call-for-help detection (`packets` builder, 23 Dec 2026)

Three interpreters from `docs/comms-format.md`. Pure Python 3.12 standard library: **no venv, no
dependencies**. Nothing calls the network; there are no callsign lookups.

| File | What |
|---|---|
| `comms/packets.py` | SatNOGS demoddata frame -> `src`, `dst`, `via`, readable `text`, `kind` (`aprs` / `ax25` / `raw`) |
| `comms/callsigns.py` | `extract(text) -> [str]`: ITU-format amateur callsigns in written text and in spelled speech |
| `comms/distress.py` | `scan(text, kind) -> {"flag", "terms", ...}`; `scan_frame(frame)` adds the APRS emergency status |
| `tests/packets/` | 47 unittest cases, including 20,000 randomly corrupted APRS frames and all cached real frames |

## How to run

```
python3 -m comms.packets data/frames/*                 # {"frames":[...]} on stdout
python3 -m comms.packets --hex 82a09ea8...              # a frame given as hex
python3 -m comms.callsigns "tu sierra papa five x-ray yankee zulu"   # {"callsigns":["SP5XYZ"]}
python3 -m comms.distress --kind morse "SOS SOS DE N0CALL"            # {"flag":true,"terms":["sos"],...}
python3 -m unittest discover -s tests/packets -v
```

From Python: `packets.parse_file(path)`, `packets.parse_files(paths)` (the CLI dict),
`packets.parse_frame(bytes_or_hex)`, `packets.parse_aprs(info, dst_call)`;
`callsigns.extract(text, spelled=True, with_ssid=False)`, `callsigns.extract_detailed(text)` (positions,
whether spelled); `distress.scan(text, kind)`, `distress.scan_frame(frame)`.

## packets

Per file, in this order:

1. KISS wrapper (`C0 00 ... C0`) is stripped if present.
2. Strict AX.25 parse: 2-10 addresses of 7 bytes, each character a shifted `A-Z 0-9 space`, extension
   bit only on the last; control byte; PID for UI and I frames. `via` lists digipeaters, `*` when the
   has-been-repeated bit is set (`DP0SNX*`). SSIDs are shown as `CALL-n`.
3. If that fails and the file is hex written as text (`82 A0 9E ...` or `82a09e...`, at least 16 bytes,
   containing a digit), it is decoded and parsed again (`hex_text: true`). The "contains a digit" rule
   keeps CW text such as `EE E E E` from being read as hex.
4. Otherwise `kind: "raw"`: printable text goes to `text` (this is what the CW decoder files are), else
   `text` is empty and `hex` has the bytes.

UI frames with PID F0 whose information field starts with an APRS data type become `kind: "aprs"` with
the parsed fields in `aprs` and a readable one-line `text`:

| APRS type | Parsed |
|---|---|
| `! = / @` position | uncompressed and compressed (base-91) lat/lon, symbol, timestamp, course/speed, `/A=` altitude, comment |
| `` ` ' `` Mic-E | lat from the destination address, lon/speed/course from the info field, symbol, Mic-E altitude, **message code** (Off Duty ... Priority, Emergency), status text |
| `:` message | addressee, text, message number; ack/rej, bulletins (`BLN`), telemetry definitions |
| `>` status | status text (optional timestamp) |
| `T#` telemetry | sequence, 5 values, 8 bits |
| `;` `)` object, item | name, alive/killed, position |
| `_` `}` `$` `<` ... | weather report, third-party, NMEA, capabilities: kept as text, not parsed further |

`aprs.emergency` (and `frame.emergency`) is true when the Mic-E message code is "Emergency" (all three
message bits zero), or the comment/status carries the word `EMERGENCY` in capitals, not followed by
NET/EXERCISE/DRILL/TEST. The Mic-E table was written from memory of APRS 1.01, chapter 10. The spec PDF
could not be fetched (aprs.org answered with a bot challenge), so it was compared with the independent
parser `aprslib` (from PyPI, in a throwaway venv, not a dependency): position and message code agree on
the 6 real Mic-E frames, and on 57,976 comparisons in total (those 6 plus random Mic-E, uncompressed and
compressed positions, limited to ones aprslib decodes to a valid latitude/longitude) there were 0
mismatches. This is a cross-check with another implementation, not a reading of the specification.

Extra keys beyond the contract: `file`, `length`, `control`, `pid`, `info` (APRS info as printable text),
`hex`, `hex_text`, `aprs`, `emergency`, `error` (file unreadable).

### Real frames (downloaded once, cached in `data/frames/`, git-ignored)

39 demoddata files from the storage URLs in `data/fixtures/observations_{AFSK,FM,CW}.json` (limit 40). Result of `python3 -m comms.packets data/frames/*`:

| Source | Frames | Result |
|---|---|---|
| ISS (RS0ISS), 6 observations | 6 | `aprs` Mic-E, via APRSAT, "ARISS-International Space Station", message code "Special", position 0.0055N 0.1667E (the beacon carries a placeholder position, not the ISS's) |
| LAPAN-A2 (YB0X-1 > APOT21 via SGATE) | 7 | `aprs` status "6C Bravo Satelit Indonesia" and `T#` telemetry |
| SONATE-2 APRS digipeater | 2 | `aprs` messages between two amateur stations, digipeated by the satellite (path `DP0SNX*`) |
| OBJECT J (57174) | 2 | `ax25` I-frame, text is key=value telemetry (`U1BS=8047;IAB=192;...`) |
| ORIGAMISAT-2, MAGNARO-II | 7 | `ax25`, binary payload -> `hex` |
| CUBEBUG 2, LAPAN A3, OBJECT AY (FM), CUTE-1.7 | 8 | `raw` (not AX.25); CUTE-1.7 is a printable hex-like beacon line |
| CW beacons (7 satellites) | 7 | `raw` text, e.g. `DP0AIS DP0AIS 0DBM`, and noisy decodes like `HELL THIS IS K` |

Totals: 15 aprs, 9 ax25, 15 raw; no exceptions. Over all 39: 0 distress flags; callsigns found include
RS0ISS, YB0X, DP0SNX, DP0AIS, JS1YRU, JJ2YXG and one false positive from a noisy CW decode (`YJ0W`).

## callsigns

Written form (also `SP5-XYZ`): prefix + one digit + suffix of up to 4 characters ending in a letter, with these rules
against false positives: a one-character prefix only for the letters with full ITU blocks
(B F G I K M N R W); no prefix starting with Q, 0 or 1; mixed case (`Sp5Xyz`) rejected; Maidenhead
locators (`JO92KF`) rejected; `key=value` keys rejected; a short stop list (B2B, P2P, W3C, MP3/MP4 ...). Portable parts
(`DL/`, `/P`, `/M`, `/MM`, `/AM`, `/QRP`, `/3`) and APRS SSIDs are dropped; `with_ssid=True` keeps SSIDs.

Spoken form: NATO/ICAO alphabet (alfa/alpha, x-ray/xray, whiskey/whisky, juliet/juliett ...), digit
words in English (plus niner, tree, fife) and Polish, single letters and digits. A run of such tokens
counts only if it splits completely into valid callsigns (fewest pieces), after trimming words at the
ends. A digit inside a suffix is allowed but costs more than a split, so "whiskey nine tango kilo five
bravo" is `W9T`, `K5B`. A written prefix with a spelled suffix ("KE4 alpha lima bravo") is read too. "I'll meet Mike at the hotel one day" gives nothing, "mike one alfa bravo golf four alfa bravo
charlie" gives `M1AB`, `G4ABC`.

## distress

`scan(text, kind)` returns `flag`, `terms` (canonical), `matches` (term, language, text as written,
position), `suppressed` (hits cancelled, with reason `negated` or `harmless phrase`), `qualifiers`
(`exercise` when drill/exercise/test wording is present; the flag is kept).

Terms: MAYDAY (also Cyrillic spellings), PAN-PAN, SOS, distress; EN emergency, help-patterns ("need
help", "send help", "help me/us", "please help", "help help", "Help!", "Help," at the start), "we are
sinking"; PL pomocy, ratunku, na pomoc, potrzebuję/wzywam/proszę o pomoc, sytuacja awaryjna; ES socorro,
auxilio, emergencia, ayuda-patterns; DE Notfall, Notruf, Seenot/in Not, Hilfe-patterns; FR au secours, à
l'aide, aidez-moi, urgence, détresse; RU помогите, спасите, на помощь, нужна помощь, бедствие,
чрезвычайная ситуация; IT aiuto, emergenza; PT emergência, ajuda-patterns.

False-positive controls: a negation cancels a hit only when nothing but filler words
("a", "need", "jest", "una" ...) stands between them, so "this is not an emergency" is quiet and an unpunctuated
"we have no engine mayday mayday" flags; per-term harmless phrases ("emergency net", "in case of emergency", "pierwszej pomocy",
"przy pomocy", "à l'aide de", "numéro d'urgence", "Socorro, New Mexico", "пришёл на помощь"); help asked
"with" something is not a call for help, unless a
danger word follows ("need help with an injured man"). `SOS` must be a whole token (not `DL1SOS`, not
`SOSNOWIEC`); in voice and packet text lower-case `sos` counts only when repeated, because "vos sos" is
ordinary Spanish. In Morse, `SOS`, `...---...`, `MAYDAY`, `HELP` and `CQD` count as whole tokens.

### Test results (real output, 23 Dec 2026)

```
$ python3 -m unittest discover -s tests/packets
..................
  distress: 63/63 positives flagged, 0/51 negatives flagged
............................
  39 cached frames: {'aprs': 15, 'raw': 15, 'ax25': 9}
.
----------------------------------------------------------------------
Ran 47 tests in 1.262s

OK
```

Those lists were written together with the rules, so they measure fit, not accuracy. Held-out checks, each
phrase set written after the rules and scored before any fix:

| Set | Calls for help flagged | Harmless phrases wrongly flagged |
|---|---|---|
| 1 (first version) | 14/15 | 6/15 |
| 2 (after the negation rewrite, mostly unpunctuated) | 19/20 | 2/20 |
| 73 LibriSpeech transcripts (read English, not radio) | - | 0/73, and 0 false callsigns |

The three errors of set 2 were then fixed and added to the tests, so set 2 is no longer held out. The sets
are small and written by the same author as the rules.

The first version cancelled a hit when a negation stood up to two words before it. That silently dropped
real calls in unpunctuated text ("no power SOS SOS", "nie mam silnika ratunku"); fixed and tested.

Known false alarms, left as they are because each fix would cost real hits: "the SOS band played", "Kids SOS charity"
(capital SOS in a name), "we had a little emergency with the coffee machine", "my rig needs help", "Help, I have
a question about the pass".

## Limits, not done

- No accuracy figure on real speech: no transcripts of real satellite voice existed when this was
  written. Run `scan` and `extract` on the speech builder's output before trusting either.
- Speech: the transcript must contain the words; Whisper sometimes writes "SOS" as "S.O.S." (handled) or
  "Sauce" (not). Other spelling alphabets (Portugal, Japan, Radio ...), "double X", and Polish/German/
  Russian letter names are not read.
- Distress: no language detection; all languages are scanned at once. No ASR-confidence weighting, no
  context window over several segments. It is a pointer for a person, not a detector to act on.
- Packets: no FCS check (SatNOGS files have none), no AX.25 2.2 extended (modulo-128) control fields, no
  APRS weather/NMEA parsing beyond the raw text, no per-satellite binary telemetry decoding (that is the
  telemetry interpreter's job; e.g. ORIGAMISAT-2 payloads stay hex).
- Positions: APRS positions of ground stations can be someone's home (research 05). The parser extracts
  them because the task asks; the page should decide whether to show only satellite or moving-station
  positions.
