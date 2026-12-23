# Communications page module (`comms-page`)

23 Dec 2026. The data format is set by `docs/comms-format.md`; where this file and that one disagree, `comms-format.md` governs.

## What it does

`web/modules/comms.js` is a page module (see `web/modules/README.md`). It:

- **Loads events** from `web/data/comms.json` (written by `comms/pipeline.py`) and falls back to `web/data/comms.sample.json` when that file is missing. It polls every 30 s. If `comms.json` turns up later, the feed switches to it and shows no toasts for that switch. Each poll replaces changed events and removes the ones that are gone, so a corrected or withdrawn call for help disappears from an open page. Bare carriers and unreadable data are hidden until "Everything" is chosen.
- **WebSocket, optional.** It also tries `ws://<host>/events` (or `wss://`) on our own server. A message can be one event, a list of events, or `{"events":[…]}`. On a static server the socket never opens, so it stops after that single try and stays on polling. If an open socket closes, it reconnects with backoff, at most 8 times.
- **Communications button.** The button shows the number of possible calls for help and turns red when there are any. It opens the feed:
  - newest first, with a filter by kind
  - the kind as a text icon: `((·))` voice, `-.-` Morse, `[#]` packet, `0101` data, `~~~` carrier
  - time in UTC and how long ago
  - satellite and station as links that select them
  - mode and frequency, the text in quotes with its language when it is not English
  - confidence, SNR, duration, the callsigns heard, LIVE for live events
  - "show on globe", a link to the source observation, and on every event the label *machine interpretation, may be wrong*
- **Pinned red section** for possible calls for help, shown above the feed. It carries a notice: Aoslos is not an emergency service; the text is a machine reading and often wrong; if someone may really be in danger, call the local emergency number (112 / 911) or the coast guard and give them the satellite, the time and the words; do not reply on air unless licensed. It also says that nothing is forwarded to authorities and nothing from 406 MHz beacons is shown. The matched terms are listed. A red ring with the label "possible call for help" stays on the globe at the receiving station. Ring and lines are in the module's own Cesium data source, because `app.js` empties `viewer.entities` on every selection (the earlier version lost its marks that way).
- **Toasts** for new events. At most 5 at once; when there are more, one summary toast. A possible call for help is a red toast that stays until clicked, and clicking it opens the feed. Clicking any other toast selects the satellite. Events are not announced on the first load, except a possible call for help from a real `comms.json` that is less than 6 h old.
- **Line from station to satellite.** When an event is announced, or "show on globe" is clicked, a glowing line from the receiving station to the satellite's live position appears for 8 s (amber, red for help). For an event older than 1 minute the line ends where the satellite was at the event's time, with a label saying which time; the orbit is propagated from the current snapshot, so this is only good for recent events.
- **Panel sections.** The satellite panel gets "Heard through this satellite" and the station panel gets "Heard by this station". Each lists up to 8 events, and the section is left out when there are none.
- **Listen live helper** in the satellite panel. It appears only for satellites with an active voice downlink (FM, FMN, NFM, AM, SSB, USB, LSB) in an amateur band (10 m, 6 m, 2 m, 70 cm), so the ISS gets 145.800, 435.400 and 437.800 MHz but not its Soyuz or space-suit channels. It shows:
  - the downlink frequencies with the maximum Doppler shift (about 2.5e-5 of the frequency, so ±3.6 kHz at 145.8 MHz)
  - the sub-satellite point and footprint radius
  - the 5 public VHF/UHF web receivers nearest to that point, with distance and whether the satellite is above their horizon now, and a link that opens the receiver

  The links are links only: the visitor tunes the receiver themselves. The helper refreshes every 20 s while the panel is open.
- **Missing names.** Live events without satellite or station show "unknown satellite" / "unknown receiver".
- **Live server on another port.** The socket is on the page's own host. `?events=<port>` (digits only, same host name) picks another port, e.g. `http://127.0.0.1:8765/?events=8766` for `server/app.py`.
- **Escaping and links.** All data goes through `api.esc`. Source links are accepted only as `https://network.satnogs.org/observations/<n>/` or as a path on our own server. Receiver links must be http(s).

The browser fetches only `data/comms.json`, `data/comms.sample.json` and the WebSocket on its own host. Nothing goes to SatNOGS.

For tests and the console, `window.aoslos.comms` gives `{ state, poll, ingest, showFeed, drawLine, feedHtml, listenInner, lines, helpMarkers }`.

## The published extract (`web/data/comms.sample.json`)

Real events from the 26 SatNOGS recordings of 22 Dec 2026, made with `python3 -m comms.pipeline --public`. What people said is left out
(`"withheld": true`), satellite beacons are complete. The invented events that the browser test needs (one call for help, live
events, callsigns from the unallocated Q series) are in `tests/comms-page/fixture.json` and never reach the page.

## How to run

The page is served as usual (`cd web && python3 -m http.server 8765`). The module loads by itself because `comms` is in `MODULES` in `app.js`. Nothing to install: plain JavaScript, no Python and no venv.

## Tests (23 Dec 2026)

```
node tests/comms-page/check_sample.js                                              -> all checks passed
NODE_PATH=<dir with puppeteer-core> node tests/comms-page/browser.js               -> 47 passed, 0 failed
NODE_PATH=<dir with puppeteer-core> node tests/comms-page/live_server.js           # needs .venvs/live and the page on 8765
```

`browser.js` runs the page with invented events (feed, help section, panels, toasts, lines, escaping, corrections and withdrawals,
700 events at once, odd values) and then against a small WebSocket server. `live_server.js` starts the real `server/app.py`, feeds
it a beacon recording and checks that the events appear on the page.

## Limits and what is not done

- **Open panels do not update.** An open satellite or station panel is not re-rendered when new events arrive; the feed is.
- **No audio player.** The feed links to the SatNOGS observation page, which has the audio and the waterfall.
- **Receiver coverage is assumed.** The listen-live helper takes every receiver that mentions VHF/UHF to cover 2 m and 70 cm.
- **One help marker per station**, not per event.
- **Toasts can cover the open feed**; they go after 12 s, help toasts stay until clicked.
- **The live server runs on its own port** (`?events=8766`). For a public site put page and server behind one reverse proxy.
- **Emergency guidance is generic** (112, 911, coast guard). Official guidance for listeners per country still has to be looked up.
