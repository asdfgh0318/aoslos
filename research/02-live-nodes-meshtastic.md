# 02 - Live volunteer nodes into a browser, and Meshtastic

Date checked: 2026-12-22. Tags: [V] seen at source today, [S] secondary only, [?] not confirmed.
Evidence dir: `/home/adam/ŻYCIE/OpenSpace/research/evidence/`, prefix `02-live-nodes-meshtastic-` (called `E:` below).

## Short answers

1. SatNOGS has no live-stream feature. A station only pulls observation jobs and uploads recordings afterwards. Live listening needs a second piece of software next to it.
2. Directories of web receivers exist (receiverbook.de, rx-tx.info), but almost all of their entries are HF KiwiSDRs. VHF/UHF is a minority and has no stable API.
3. No SatNOGS station is linked to Meshtastic. Searching 4,646 station descriptions found zero mentions of Meshtastic. The "mesh" hits are mesh-reflector dishes.
4. Nobody operates a Meshtastic-to-satellite relay today. The repos that claim one are 0-star prototypes. Realistic Meshtastic use is a low-bitrate alert and heartbeat channel for off-grid nodes.

## A. Live reception

### A1. How a SatNOGS station works

- The client "pull[s] observation jobs from SatNOGS Network and execute[s] them on the station host (usually a Raspberry Pi)", spawns SatNOGS Radio scripts to demodulate, and can "optionally control a Hamlib compatible rotator". [V] https://docs.satnogs.org/projects/satnogs-client/en/stable/
- Repos moved to GitLab: https://gitlab.com/librespacefoundation/satnogs [V]
- Network size via `GET https://network.satnogs.org/api/stations/?format=json` (one 3.6 MB response, no key, no pagination, cached 1 h): 4,646 stations, **314 Online**, 45 Testing, 4,287 Offline. [V] (corrected by fact-check 2026-12-22: https://network.satnogs.org/api/stations/?format=json - live counts drift by a few between calls) E: `status-counts.txt`, `stations-online.json`
- Of the ~314 online, at least 292 list a VHF or UHF antenna entry (more with combined-band entries such as "HF, VHF, UHF, L"). 120 have an antenna covering 137 MHz. [V, my count of the API output]
- Each station record has `lat`, `lng`, `antenna[]` (frequency range, type), `client_version`, `observations`, `status`. No receiver or SDR model field. The SDR model only appears in free-text `description`. [V] E: `stations-sample.json`
- One SDR can do one job at a time. Live streaming during an idle gap must hand the dongle back before the next scheduled observation. Stopping a streamer before a job is a custom integration; no SatNOGS-provided hook was found. [?]

### A2. Ways to put a node on the web

| Option | Spectrum | Multi-user | Notes |
|---|---|---|---|
| OpenWebRX / OpenWebRX+ | VHF/UHF, any SDR | yes, each user tunes inside the SDR's passband | "multi-user SDR receiver software with a web interface", WebSocket + Web Audio, csdr demodulators, many SDR types [V] E: `openwebrx-readme-head.txt` (source https://github.com/jketterl/openwebrx). Receiverbook lists 444 OpenWebRX instances [V]. Best fit for audio and waterfall. |
| KiwiSDR | HF only | yes, 14 channels (I did not verify the 14) | README: "SDR covering the 10 kHz to 30 MHz (VLF-HF) spectrum" [V] https://github.com/jks-prv/KiwiSDR. Not usable for VHF/UHF satellites. |
| WebSDR (PA3FWM) | per site | yes | Closed source, 102 entries on receiverbook [V]. Embedding is up to each site owner. |
| rtl_tcp, SpyServer, SoapyRemote, SDR++ server | raw IQ over TCP | one client per dongle in practice | Client needs desktop software; not browser-native. No source fetched today. [?] |
| Custom: demod on the node, Opus or decoded frames over WebSocket/WebRTC | any | unlimited for audio | You write it, but it gives the lowest bandwidth. Calculation, not measured: raw 8-bit IQ at 2.4 MS/s is about 38 Mbit/s, which is why raw IQ to browsers does not scale. Narrow FM audio in Opus is tens of kbit/s. |

For weather satellites the useful stream is not audio: it is demodulated soft symbols or a finished image (see the weather report in this folder). Streaming decoded products costs much less than streaming spectrum.

**Security.** An open port on a home Raspberry Pi is a bad default. Use an outbound tunnel the owner controls (WireGuard, Cloudflare Tunnel or a reverse SSH tunnel) or a relay your server runs. OpenWebRX has an admin-side user-connection view and bans [V] https://github.com/luarvique/openwebrx. Bandwidth per listener and latency were not measured today. [?]

### A3. Public receiver directories

| Directory | Count (2026-12-22) | API / embedding |
|---|---|---|
| receiverbook.de | 1,218 locations; 691 KiwiSDR, 444 OpenWebRX, 102 WebSDR [V] E: `receiverbook-counts.txt` | The map page embeds the full list as inline JSON (`label`, `location`, `url`, `type`, `version`). `/api` and `/about` return 404. No documented API or terms found, so reuse needs the operator's permission. [V/?] |
| rx-tx.info | "Displaying 1 - 50 of 2463" SDR receivers, filter by band (VLF to SHF) [V] | HTML table and map only. No API seen. |
| websdr.org | frameset page only [V] | no list API |
| sdr-list.xyz | JS app, content not readable by curl [?] | unknown |
| kiwisdr.com/public | page returned empty to curl [?] | |

Practical consequence: link out to a receiver's own URL (new tab) instead of embedding. Many are plain `http://` on non-standard ports, so a https page cannot iframe them without mixed-content errors. [S, normal browser behaviour]

### A4. Other volunteer ground-station networks

| Network | Facts | API / licence |
|---|---|---|
| TinyGS | "open network of Ground Stations ... to receive and operate LoRa satellites, weather probes and other flying objects" [V] https://github.com/G4lile0/tinyGS . Hardware is ESP32 + SX127x/SX126x, 433 MHz and 868-915 MHz versions. Webapp at https://app.tinygs.com/ shows per-satellite packet counts (Tianqi, FOSSA) [V]. Station count not retrievable: `tinygs.com/stations` returns 404 and the webapp is JS. [?] | Firmware GPL-3.0 [V, GitHub API]. README: "we are developing an API to access data" and a wiki page "Programmatic API" exists. All 6 guessed `api.tinygs.com` and `tinygs.com/api` paths returned 404 [V]. The wiki page does document a token-authenticated API (Bearer token from the Telegram bot; station TX endpoint; "public endpoints will answer without authentication" with a lower query quota; marked as still in development, base URL not legible in the page text), so "no documented API" is wrong (corrected by fact-check 2026-12-22: https://github.com/tinygs/tinyGS/wiki/Programmatic-API) Data channel via Telegram. MQTT is used by the stations (PubSubClient listed as a dependency) but the broker is not public. [S/?] |
| SatNOGS | see A1 | public REST, no key [V] |
| AMSAT, others | not investigated in this pass [?] | |

## B. Meshtastic

### B1. Are ground stations linked to it?

- SatNOGS: no. Of 4,646 descriptions, "meshtastic" matches 0; "mesh" matches 3, all mesh dishes (#2991, #3442, #4030). [V] computed on the API dump.
- Searching GitHub for "meshtastic satellite" returns 18 repos, none from SatNOGS or TinyGS [V] E: `github-meshtastic-satellite-search.txt`. Relevant ones:
  - `meshsat/meshsat` (112 stars, GPL-3.0, pre-release): bridges Meshtastic to **Iridium**, SMS, APRS. README says it "has never been deployed to a real user". [V] https://github.com/meshsat/meshsat
  - `DarrenEdwards111/MeshXT-Satellite` (0 stars): claims Meshtastic to Lacuna Space LoRa satellites. Lacuna is a commercial service; not verified. [?]
  - `danamald/neighborhood-intel-station`: a dashboard combining NOAA imagery, Meshtastic and RF. A hobby example of the same idea. [V from search description]
- Conclusion: the link between ground stations and Meshtastic would be new work, not an existing integration.

### B2. Bands and rules

From Meshtastic's LoRa region table [V] https://meshtastic.org/docs/configuration/radio/lora/ (E: `meshtastic-lora-config-page.txt`):

| Region | Range MHz | Duty cycle | Power dBm |
|---|---|---|---|
| US | 902-928 | 100% | 30 |
| EU_433 | 433-434 | 10% | 10 |
| EU_868 | 869.4-869.65 | 10% | 27 |
| ANZ | 915-928 | 100% | 30 |
| ANZ_433 | 433.05-434.79 | 100% | 14 |
| LORA_24 | 2400-2483.5 | 100% | 10 |

(The page mixes some rows after text extraction; check the live table before quoting. [?])

Overlap with satellite LoRa: TinyGS hardware works at 433 and 868-915 MHz. Meshtastic uses the same chips, and RadioLib supports SX127x/SX126x/LLCC68/LR11xx. The same 433 MHz module could in principle listen to both, but one radio listens to one setting at a time. An 868 MHz Meshtastic mesh does not see 400-436 MHz satellites. A satellite pass of a few minutes would need the node to leave the mesh. [S, inference]

Satellite downlinks use their own LoRa parameters (spreading factor, bandwidth, sync word), which differ from Meshtastic presets. A Meshtastic node cannot decode a LoRa satellite packet without custom firmware. [S, inference]

Legal: transmitting on 433 or 868 needs the regional duty-cycle limits above. Uplinking to a satellite needs that satellite's operator permission or an amateur licence. Receive-only use has no such limit.

### B3. Meshtastic public MQTT

- Default topic: `msh/REGION/2/e/CHANNELNAME/USERID`; if no broker is set, the device uses the official Meshtastic broker. [V] https://meshtastic.org/docs/software/integrations/mqtt/ (E: `meshtastic-mqtt-page.txt`)
- The public broker has a zero-hop policy ("does not fully propagate through local mesh networks"), restricts location precision, and filters portnums. [V]
- Maps exist: map.meshtastic.org (JS app, 200) and meshmap.net ("A nearly live map of Meshtastic nodes seen by the official Meshtastic MQTT server") [V]. No documented API; I did not look further. [?]

### B4. What Meshtastic could realistically do for a ground node

Meshtastic is a text-and-telemetry mesh with packets of the order of 200 bytes and a 10% airtime limit in the EU bands. The packet-size figure (233 bytes) was not found on the mesh-algo page and is [?]. Bitrate is hundreds of bits per second at best.

| Use | Feasible | Limit |
|---|---|---|
| Node heartbeat (online, SDR busy, temperature) | yes | few bytes every few minutes |
| Pass alert "NOAA 19 rising, 32 deg" to nearby people | yes | text only |
| Decoded short frames (CW ID, AX.25 text, APRS position, SOS keyword) | yes | tens of bytes each; filter before sending |
| Satellite telemetry summary (battery V, temperature) | yes | summary only |
| Audio, waterfall, LRPT or APT images | no | an APT image is megabytes; at 10% airtime this takes days |
| Remote control of the node | risky | needs authentication; the public mesh is not private |

Design idea: the node posts compact JSON to its own MQTT topic (private channel with a PSK, private broker) via a local gateway, and the web app bridges that topic. Do not put it on the public broker.

## Could not retrieve

- https://www.kiwisdr.com/ and kiwisdr.com/public: empty to curl.
- https://sdr-list.xyz: JS-only page, no data seen.
- TinyGS station count, API docs and MQTT topics: https://tinygs.com/stations, https://app.tinygs.com/ stations list, https://api.tinygs.com/v1/stations (404).
- OpenWebRX bandwidth and user-limit docs; SpyServer, SoapyRemote, SDR++ server docs.
- Meshtastic payload limit; meshmap.net or map.meshtastic.org API.
- SatNOGS client API for pausing observations; AMSAT and other networks.

## Open questions for the owner

1. Is v1 listen-only (receive and display) or does it include transmitting? This decides licence and legal work.
2. Do you want to run a relay server (WireGuard and WebRTC) or only link to nodes' own pages?
3. Who runs the first nodes: your own, or recruited SatNOGS owners? A call for owners needs a clear opt-in and an agreement about priority for scheduled SatNOGS jobs.
4. Is Meshtastic a goal in itself, or only a fallback alert channel?
5. Is TinyGS worth integrating given its API is only a wiki-documented, in-development one, or should we ask its maintainers? (corrected by fact-check 2026-12-22: https://github.com/tinygs/tinyGS/wiki/Programmatic-API)

## Risks / blockers

- Legal: receiving is mostly unrestricted, but published decoded content such as a person's radio talk may be protected (privacy and interception law varies by country). Transmitting needs a licence. Not researched in this file.
- Technical: one SDR, one job; home upload bandwidth; NAT; the SatNOGS API returns one 3.6 MB file with no incremental cursor; 93% of the stations are offline, so most of the map would be greyed out.
- Community: operators may not want their location and uptime exposed or their dongle shared. receiverbook has no stated terms for reuse. TinyGS has only an unstable, in-development wiki-documented API (corrected by fact-check 2026-12-22: https://github.com/tinygs/tinyGS/wiki/Programmatic-API).
- Overclaim risk: "Meshtastic-to-satellite" projects found are prototypes or use Iridium; none is a proven LoRa-satellite relay.
