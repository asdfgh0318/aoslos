# Communications data format (contract between interpreters, pipeline and page)

All interpreters are Python modules under `comms/` with a CLI that prints one JSON object to stdout:

| Module | CLI | Output |
|---|---|---|
| `comms.activity` | `python -m comms.activity FILE.ogg` | `{"segments":[{"start":s,"end":s,"kind":"voice"\|"morse"\|"data"\|"carrier","snr_db":x}]}` |
| `comms.speech` | `python -m comms.speech FILE.ogg [--start s --end s]` | `{"model":"…","segments":[{"start":s,"end":s,"text":"…","lang":"en","conf":0..1}]}` |
| `comms.morse` | `python -m comms.morse FILE.ogg` | `{"segments":[{"start":s,"end":s,"text":"…","wpm":x,"conf":0..1,"tone_hz":x,"snr_db":x}]}` |
| `comms.packets` | `python -m comms.packets FRAME_FILE…` | `{"frames":[{"src":"…","dst":"…","via":[…],"text":"…","kind":"aprs"\|"ax25"\|"raw"}]}` |
| `comms.callsigns` | `extract(text) -> [str]` | callsign-shaped tokens, no lookups |
| `comms.distress` | `scan(text, kind) -> {"flag":bool,"terms":[…]}` | possible call for help |

Times are seconds from the start of the recording. Each module also exposes the same as a function
returning the dict, so the pipeline can import it.

`web/data/comms.json`, written by `comms/pipeline.py`, read by `web/modules/comms.js`:

```json
{"generated":"2026-12-22T21:00:00Z","events":[{
  "id":"15701494-0", "time":"2026-12-22T14:02:11Z", "duration_s":7.5,
  "kind":"voice", "sat":"<sat_id from snapshot>", "norad":27607, "sat_name":"SAUDISAT 1C",
  "station":4460, "station_name":"…", "freq":436795000, "mode":"FM",
  "text":"…", "lang":"en", "conf":0.62, "callsigns":["SP5XYZ"],
  "help":false, "help_terms":[], "snr_db":14.2, "live":false,
  "source":"https://network.satnogs.org/observations/15701494/"}]}
```

`kind` is one of voice, morse, packet, data, carrier. `live` is true for events from a live stream.
`text` is empty for data and carrier. Events are sorted newest first.

- `conf` is null when nothing measured one (packets, withheld text). `snr_db` is null when no signal was detected in the audio.
  It means noise quieting for FM and tone over noise for Morse, so the two cannot be compared.
- `lang` is `"und"` when the model does not say which language it heard, and empty for everything that is not speech.
- `id` stays the same when the feed is rebuilt. An event with a known id replaces the old one; an event that is gone is withdrawn.
  The live server can also send `{"id":"…","withdrawn":true}`.
- Optional fields: `uncertain` (always true for speech, and for Morse under 0.75), `withheld` (people said something, it is not
  published), `frames` (number of unreadable data frames), `offset_s`, `wpm`; live only: `pending`, `delay_s`, `interpreters`.

`web/data/comms.json` goes to the public page, never into the repository. The repository gets `comms.sample.json`, made with `python3 -m comms.pipeline --public`.
