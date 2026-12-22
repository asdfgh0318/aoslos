# 00 - Synthesis of the research (22 Dec 2026)

Written from reports `01`-`07` after the fact-check pass. Where this file and a report disagree, the report governs. Tags follow the reports: [V] seen at source that day, [S] secondary, [?] unconfirmed.

How it was produced: 7 topic researchers, then 2 fact-checkers who re-tested 54 claims at the source (45 confirmed, 4 wrong and corrected, 3 outdated by small live-count drift, 2 could not be checked), then 1 gap critic.

## What holds up

| Part of the idea | Verdict | Basis |
|---|---|---|
| Globe with all stations and satellites, and what each transmits | **Feasible now** | SatNOGS DB and Network APIs are open for satellites, transmitters, TLE and stations [V] (01). The owner's transmitter counts match the live API exactly for `status=active` (2,924 active of 5,224) [V]. |
| "What data can it provide" per satellite | **Partly** | Mode and frequency for every transmitter; named telemetry fields for only 96 of 1,624 satellites with an active transmitter, about 6% [V] (01). 97 in-orbit satellites have recent frames on the SatNOGS dashboard (06). |
| Live VHF/UHF listening through a consenting node | **Feasible, in two steps** | SatNOGS has no live stream; one SDR does one job at a time [V] (01, 02). Step 1: link to receivers that are already public (receiverbook.de lists 444 OpenWebRX and 102 WebSDR sites) (02). Step 2: our own audio-only node agent over an outbound tunnel (07). Sharing the SDR with scheduled observations has no public solution yet; a 2020 forum thread asks for it. |
| Weather overlay from all nodes | **Much smaller than imagined** | NOAA-15/18/19 were decommissioned in 2025 [V]. Meteor-M N2-3 and N2-4 LRPT is the only practical VHF source. Only about 4-5 SatNOGS stations deliver images, none georeferenced; about 11 stations cover 1.7 GHz, so HRPT is practically nil (03). Build it as NASA GIBS base imagery plus a sparse crowd layer re-projected from the TLE. |
| Showing what people send to satellites | **Only for relays, text first** | A node hears the downlink. A person's message is visible only if the satellite re-transmits it: FM repeaters, linear transponders, digipeaters, QO-100 (05). The status of several repeaters is only a catalogue flag, not proof (05 vs 06). Text packets (APRS via ISS, AX.25 frames) are the practical start. Speech-to-text on satellite FM: nothing published found. |
| SOS display | **Not as stated** | No workable detection method was found. Cospas-Sarsat IDs and positions should not be published; the app must not look like an emergency service (05, 07). Official guidance on what to do when distress is heard was not retrieved. |
| Ground stations linked to Meshtastic | **None found** | 0 of 4,646 station descriptions mention it; satellite-relay repos are prototypes [V, negative claim] (02). Realistic use: heartbeat, pass alerts and short decoded frames; no images or audio. |
| Extra modules | **Good candidates** | Pass predictor with alerts, "receivable now" index, telemetry health pages, coverage/gap map, SondeHub radiosonde layer (06). A 33-satellite candidate table is in 06. |

## Things that change the plan

1. **A similar project already exists.** `confinia/overwatch` (AGPL, public since July 2026): a MapLibre globe of 23 decodable satellites with telemetry dashboards and lines to the stations that heard them, plus a free API [V] (07). It has no live listening, no weather layer, no message feed and not the full catalogue. Decide whether to interoperate, contribute, or build alongside; do not announce a competitor without talking to them and to Libre Space first.
2. **Only about 314 of 4,646 stations are online** [V] (live count drifts by one or two). The grid is real but thin; the coverage/gap map is therefore a core feature, not an extra.
3. **The SatNOGS API throttles hard.** 60 requests/hour anonymous for observations; HTTP 429 seen after 8-20 calls [V]. Visitors must never hit SatNOGS: our ingest polls gently into our own cache, with a token and a descriptive User-Agent, and we tell Libre Space before launch.
4. **Catalogue numbers passed 5 digits in July 2026** [?] (CelesTrak timed out during fact-check; only the API note about numbers above 100000 was seen). Ingest OMM/JSON, not classic TLE text.
5. **Funding deadline:** the NLnet open call closes 3 Jan 2027, 12:00 CET, EUR 5,000-50,000, open licence required, proposal text must be written by a person [V] (07).

## Contradictions between reports, and how they are resolved here

- **Licence.** 04 suggests MIT/Apache; 07 suggests AGPL-3.0. Proposal: **AGPL-3.0**. It matches SatNOGS, OpenWebRX and overwatch, lets us reuse their code, and keeps a community project from being closed off. Owner's decision.
- **Renderer.** 04 recommends CesiumJS and asks for a one-day test against MapLibre globe with 30k points; 07 leaves both open. Not settled: run the test.
- **APT.** 01 shows no active APT transmitter in the DB; 03 saw NOAA-15 APT observations on 18 Dec 2026; 07 still lists APT in v1. Resolved: APT is out of v1, Meteor LRPT only.
- **Meshtastic.** 02 sees a small role; 07 cuts it for now. Resolved: later module, text-only.
- **TinyGS API.** 05 says none; fact-check of 02 found a token-authenticated API documented on the wiki, still in development. Treat as available but unstable.
- **Repeater status.** 05 lists SO-50, IO-117 and others as active from the catalogue; 06 shows IO-117 stale since January 2025 and SO-50 without frames. Trust recent observations, not the catalogue flag.

## Not answered by the research

- How a node would work with no internet at all (only a text fallback over Meshtastic was considered).
- Routing: how the app picks "a node in that region" for live listening.
- Voice transcription quality on real satellite audio.
- Who is the legal operator, moderation, and governance of a community project.
- Space-weather layers; ESA, AMSAT and Libre Space funding; hosting prices (the figures in 07 are unverified estimates).
- Whether `simplifaisoul/osiris` is the "project Osiris" the owner meant.

## Decisions for the owner

1. Licence: AGPL-3.0 (proposed) or permissive.
2. Relationship to `confinia/overwatch` and Libre Space: write to them before or after the first demo.
3. Apply to NLnet by 3 Jan 2027 or not.
4. Message module scope: amateur-service text only, no positions, in the first version?
5. Weather: accept Meteor LRPT plus GIBS as the first version?
6. Who operates the public site (private person, association), and in which country.

## Proposed order of work

1. Globe + catalogue from a cached snapshot (stations, satellites, transmitters, orbits). Renderer test first.
2. "Receivable now" and pass prediction for any point; coverage/gap map.
3. Links to public receivers near a chosen region.
4. Message feed from public text sources.
5. Weather layer (GIBS base, Meteor crowd layer).
6. Node agent for live audio, after agreeing the rules with Libre Space.
