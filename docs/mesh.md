# Meshtastic for the ground segment (built 2026-12-23)

Role (PLAN.md): the mesh is backhaul for short text, not a receiver.

| File | What it does |
|---|---|
| `tools/mesh_bridge.py` | comms events to mesh alerts (`send`), off-grid result to text (`encode`), mesh text back to comms events (`listen`) |
| `ingest/mesh.py` | node positions for the map; no network access |
| `web/modules/mesh.js` | toggle "Meshtastic nodes", node panel, what the mesh can and cannot carry |

**No radio was attached. Nothing was transmitted or received over the air, and no broker was contacted.**

## Why the map is empty until someone opts in

Pages read on 2026-12-23 (copies in `data/mesh/terms/`, git-ignored):

- <https://meshtastic.org/docs/software/integrations/mqtt/>: the public server is described as a service for
  connecting devices; on the default key it shares only "imprecise location data (10-16 bits)". I found no
  text that grants third parties collection or republication of positions, and none that forbids it.
- <https://meshtastic.org/blog/recent-public-mqtt-broker-changes/> (24 Aug 2024): subscribe-to-all was removed
  because "public mesh maps were now storing and, in some cases, tracking node positions over time", and users
  "may not have been aware that this information was being shared publicly online".
- <https://meshtastic.org/docs/legal/privacy/>: with MQTT enabled, "location data may be accessed by third parties".
- Subscribing needs the broker's shared user name and password (published in the module docs). The task
  rules say no accounts and no keys.
- <https://meshmap.net/> serves `nodes.json` and states no reuse terms for that data (its code is AGPL-3.0).
  It was not fetched. map.meshtastic.org: no documented API or terms found (only the empty app page was fetched).

So this is a judgement, not a clear legal prohibition: no permission, plus a stated privacy concern about
exactly this use. To change it, ask the Meshtastic project (and the meshmap.net author) in writing. Owner's call.

Real nodes can be shown by opt-in: `python ingest/mesh.py --from-json nodes.json` keeps only records with
`"consent": true`, drops hardware ids and positions older than 7 days, and coarsens to at most 14 bits
(about ±1.5 km north-south; our own cap). Output `web/data/mesh.json` (git-ignored), the only file
the page reads. The coarsening reproduces the firmware's bit masking as I understand it; it was not checked
against the firmware source.

## Running the bridge

```
python tools/mesh_bridge.py send web/data/comms.sample.json                  # dry run, needs no packages
python tools/mesh_bridge.py send web/data/comms.json --send --channel 1      # radio on USB (or --host H)
python tools/mesh_bridge.py encode --kind morse --norad 28895 --freq 437463000 --conf 0.8 --text "DE ..."
python tools/mesh_bridge.py listen --station-map '!a1b2c3d4=37' --channel 1  # gateway
echo '!a1b2c3d4 AOS1;m;28895;<unix time>;437463;80;DE ...' | python tools/mesh_bridge.py listen --stdin --station-map '!a1b2c3d4=37'
```

`send` and `encode` are dry runs unless `--send` is given. `send` runs once over a file; for continuous use
run it from the same timer as the comms pipeline.

**Alert text**: `Aoslos voice SAUDISAT 1C via M0SZT 12-20 16:00Z 436.795: <text> (auto 58%)`, at most 200 bytes
by default (`--limit` 180..233; 233 is `DATA_PAYLOAD_LEN` in meshtastic 2.7.11). Cuts never split a character.

**Station result**: `AOS1;kind;norad;unix_time;freq_kHz;conf_percent;text`, kind `v m p d c`.

Policy on a live radio:

- files marked `"sample": true` are refused, so test data is never transmitted;
- a possible call for help (event flag or `comms.distress`) needs `--allow-help`, and the alert never quotes
  the heard words, so no distress phrase goes back on the air;
- no repeats (`data/mesh/sent.json`), nothing older than `--max-age-min` (60), `--min-interval` 60 s between
  packets, at most 5 per run. These numbers are our choice, not computed from airtime;
- 406.0-406.1 MHz is never relayed; position patterns (APRS plain and compressed, decimal degrees) are replaced
  by `[position]`;
- `--channel` is mandatory. Use a private channel with its own key.

**Gateway trust**: only nodes in `--station-map` are accepted and the station id comes from that map, not from
the message. Messages older than 48 h or malformed are dropped. Node ids can be forged by anyone holding the
channel key. Events go to `data/mesh/inbox.json` (comms format plus `via`, `mesh_node`; `source` empty).

## Tests

Dependencies, venv `.venvs/mesh` (Python 3.12): `meshtastic` 2.7.11, `pytest` 9.2.0; puppeteer-core for the page.

```
.venvs/mesh/bin/python -m pytest -q -p no:cacheprovider tests/mesh
  43 passed
NODE_PATH=<puppeteer-core dir>/node_modules node tests/mesh/page.js      # server on :8765
  ok   without a node file the panel says there are none
  ok   overview explains what the mesh cannot carry
  ok   clicking a node opens its panel (TEST NODE)
  ok   switching off closes the panel
  ok   no page errors []
  ok   no request to meshtastic, meshmap or satnogs []
```

One test uses the real library's `MeshInterface(noProto=True)` to check that a 233-byte text is accepted and a
longer one rejected. Screenshots `~/aoslos-shots/mesh-overview.png`, `mesh-node.png` were looked at (taken before
the client dot colour was changed from pink, which looked like the web receivers, to tan).

## Limits and not done

- Serial/TCP connection, real reception (the `meshtastic.receive.text` fields), ACKs and delivery are untested
  without hardware. `encode --send` waits 2 s before closing the port; that delay is a guess.
- No pass alerts ("ISS in 10 minutes") and no heartbeat messages yet.
- Position stripping is pattern based: positions written in words or other formats pass through.
- The panel's "1 MB image is about 5,000 packets" is 1,000,000 / 200; the 10% EU airtime figure is from research 02.
- MQTT bridging to a private broker is not built.
