# 07 - Architecture, community, cost, licence, roadmap, risks

Date: 2026-12-22. Evidence dir: `research/evidence/` (prefix `07-architecture-legal-`; other topics' files are cited by their own names).
Tags: [V] seen at source today, [S] secondary only, [?] not confirmed. Anything unmarked is my design proposal, not a fact.

## 1. Reference architecture (one person, boring tech)

Principle: **visitors never hit upstream APIs.** Everything is polled by your own ingest, cached, and served from your own store. A community project already does exactly this and said so on the LSF forum: "Everything is cached in Postgres on my side - visitors never hit SatNOGS; my ingest polls /api/telemetry/ gently (~23 requests per 30 min)" [V] (`07-architecture-legal-forum-threads.txt`, https://community.libre.space/t/15069).

| Layer | MVP choice | Why / alternative |
|---|---|---|
| Ingest | Python workers (APScheduler or cron + systemd) | Same language as SGP4, SatDump wrappers, gr-satellites. Alternative: Go (single binary), but you lose the Python radio ecosystem. |
| Sources | SatNOGS DB (satellites, transmitters, TLE), SatNOGS Network (stations, observations), CelesTrak GP JSON (see 04), TinyGS, APRS-IS (see 02/05) | One adapter per source; every adapter writes to the cache with a `fetched_at` and source attribution. |
| Store | **Postgres + PostGIS** (one container) | Stations/satellites/observations are relational and geographic. SQLite would work for the 2-week MVP; the cost of starting on Postgres is small and avoids a migration. |
| Blobs | Object storage (S3-compatible: Hetzner/Backblaze/Cloudflare R2) | Decoded images, COG tiles, audio clips. Link to SatNOGS-hosted artifacts instead of copying them where possible. |
| API | **FastAPI** | Typed, OpenAPI for free, async WebSockets/SSE, same process language as workers. Node is fine for realtime but splits your stack; Go is lowest RAM but slowest to write. |
| Realtime | SSE for one-way feeds (station status, new messages); WebSocket for the node tunnel and live audio control | SSE passes through every proxy and needs no library. |
| Frontend | MapLibre GL globe projection or CesiumJS + satellite.js | The forum project propagates SGP4 server-side every 15 s and `setData()`s GeoJSON; its author notes the client-side alternative: "satellite.js gives you SGP4 in the browser, so for tens of satellites you can compute exact positions per animation frame" [V] (same file). For thousands of satellites propagate in the browser in a Web Worker; MapLibre is BSD-style, CesiumJS Apache-2.0 [V] (`07-architecture-legal-upstream-licences.txt`). |
| Imagery tiles | Decoded pass -> georeferenced GeoTIFF -> COG on object storage -> **titiler** (MIT [V]) dynamic tiles, or pre-cut to **PMTiles** (single file, range requests, no tile server) | PMTiles is the cheaper option for a hobby deploy: static file behind a CDN. titiler only if you need on-the-fly reprojection/colour. |
| Decode jobs | Containers running **SatDump** (GPL-3.0 [V]) and **gr-satellites** (GPL-3.0 [V]) behind a Redis/Postgres queue | Run them as separate processes (not linked into your code) - see licence section. |
| Proxy/TLS | Caddy | Automatic HTTPS, one config file. |

Etiquette facts that shape the ingest design (all from the SatNOGS source/evidence, see `01-satnogs-data.md`):
- Network anonymous API throttle defaults in source: observations `60/hour` anon, `240/hour` authenticated, stations `256/hour` anon [V] (`01-satnogs-data-network-throttle-settings.txt`). I got HTTP 429 after ~8 requests in ~3 minutes on `/api/observations` [V] (`01-satnogs-data-network-throttle.txt`).
- `/api/stations/` returned the whole list in one 3.6 MB response (4,646 entries; `page_size=1` was ignored) with `cache-control: max-age=3600` and `expires` one hour ahead [V] (`07-architecture-legal-satnogs-network-headers.txt`, `07-architecture-legal-network-stations.json`). **Poll stations at most hourly**; the server tells you it is fine to cache for an hour.
- The satnogs-client itself polls Network every 60 s and posts every 180 s [V] (`01-satnogs-data-client-settings.txt`), so ~60 s is the upstream's own idea of "live". Do not go below it.
- An authenticated token gets 4x the observation quota; get a read-only token with a descriptive User-Agent and contact URL (project page, not your personal data).

## 2. The "owner grants access to a node" feature

Hard fact first: a SatNOGS station is **scheduled by the Network**. Its software only runs observations when told to, and a station owner "can schedule observations" on own stations while others schedule on "online & available" stations [V] (`01-satnogs-data-wiki-permissions.txt`). The SDR is therefore a shared, busy resource. A forum user asked this exact question in 2020: "Could be possible to have running Satnogs and Openwebrx sdr server at the same time? Would be nice to have the possibility to listen our Satnogs receivers without crashing Satnogs observations." [V] (https://community.libre.space/t/6413, `07-architecture-legal-forum-threads.txt`). No answer recorded in my fetch of the first posts [?] - read the thread's replies before designing.

### Options

| | A. Deep-link to owner's OpenWebRX | B. Node agent, outbound tunnel, audio only | C. Node agent, IQ relay |
|---|---|---|---|
| Owner effort | Already running OpenWebRX (AGPL-3.0 [V]) and publishes URL | Run one extra container | Same, plus upload bandwidth |
| Ports opened | Owner's problem (usually port-forward or reverse proxy) | None (outbound only) | None |
| Your cost | Zero | Relay CPU/bandwidth: Opus 24-64 kbit/s per listener (my engineering estimate, [?] until measured) | Raw IQ at e.g. 48-250 kS/s is 1.5-16 Mbit/s per stream: not viable at scale |
| Control over consent, schedule, abuse | None | Full | Full |
| Collision with SatNOGS | Owner's issue | Agent can yield | Agent can yield |
| Verdict | **Ship first** (days of work) | **v1 target** | Cut |

Option A is also what OpenWebRX operators already expect: list known OpenWebRX/KiwiSDR/WebSDR receivers (see 02 for ReceiverBook counts) as "listen now" links; the globe shows them next to SatNOGS stations.

### Option B design (agent)

- A small container next to satnogs-client. It reads audio from the owner's SDR **only when the owner-defined window allows it**.
- **Outbound tunnel**: reverse WebSocket (agent dials `wss://relay/agent`) for the MVP. It is the simplest, works through NAT and corporate proxies, and needs no UDP. WebRTC data/audio channels give lower latency but add STUN/TURN (TURN relay bandwidth is the cost anyway). WireGuard gives a full network path to the owner's LAN, which is **more access than needed** and a bigger consent/security problem - reject.
- **Consent**: owner registers the agent with a one-time code from the web UI; per-station settings: allowed bands, allowed hours, max listeners, audio only vs. none, public vs. invited. Revocation = one button that invalidates the agent token and drops the socket; the agent also has a local kill switch (stop container).
- **Never collide with SatNOGS**: the agent pulls the same Network job list (public `/api/jobs/` for the station is authenticated by the station's own key, so the agent must not hold that key) - safer: the owner lists "blocked" times, and the agent reads satnogs-client's local status/`SATNOGS_OUTPUT_PATH` activity or an explicit "SDR busy" flag [?]. Default: **observations always win; agent tears down the stream when the SDR is claimed.** Unresolved question for the owner and the LSF (section 3).
- **Bandwidth**: Opus mono 24-64 kbit/s; cap listeners per node (e.g. 5) and per IP; fan-out from your relay, not from the owner's uplink (owner sends one stream).
- **Abuse controls**: owner-only transmit is out of scope (receive only); rate-limit listeners; relay never stores audio unless owner opts in; takedown contact; ToS: users must not use the stream to intercept non-amateur/protected services (legal, section 7).

## 3. Working WITH the SatNOGS / Libre Space community

| Channel | What I saw | Source |
|---|---|---|
| Forum https://community.libre.space | Active as of Dec 2026. Search found directly relevant recent posts: a globe-based "control room" on SatNOGS telemetry (Jul 2026, AGPL, open API) [V]; "CubeSat C2: a self-hosted mission control stack" (Dec 2026) [V]; "SAN Network - looking for feed contributors" (Nov 2026) [V]; "SatNOGS DB Release 1.76" (Aug 2026) [V] | `07-architecture-legal-forum-search.txt` |
| Code | GitLab `librespacefoundation/satnogs/*`; the GitHub `satnogs/*` mirrors are archived (last push 2018) [V] | `01-satnogs-data.md` |
| Wiki | https://wiki.satnogs.org/Contribute exists [?] (corrected by fact-check 2026-12-22: https://wiki.satnogs.org/Contribute returns HTTP 404, the page does not exist; only redirect stubs such as "SatNOGS DB/Contribute" and a "Software contribution" section turn up in wiki search) | `07-architecture-legal-wiki-contribute.txt` |
| API docs | `db.satnogs.org/api/schema/` (OpenAPI) declares the licence "AGPL 3.0" [V] | `07-architecture-legal-db-schema-info.txt` |

Prior art means **do not start by announcing a competitor**: the forum globe project (confinia "overwatch") already shows ~23 decodable satellites and station reception lines. Compare it in your NLnet "compare with other efforts" answer and consider contributing or interoperating rather than duplicating. I did not find a forum thread proposing live streaming from stations [?] - the searches `live stream`, `globe`, `OpenWebRX` returned only the items above (search is keyword-based, so absence is weak evidence).

Recommended sequence: (1) post a short introduction in the forum with the MVP screenshot and your polling plan *before* launch, ask whether LSF wants read-only token use, a station-opt-in flag, or a hosted-by-LSF path; (2) open an issue on `satnogs-network` asking for an official "station allows public live listening" field rather than building a side registry; (3) attribute: CC BY-SA requires attribution for data [V] (`01-satnogs-data-network-about.txt`); show "Data: SatNOGS DB/Network, CC BY-SA 4.0" and link back on every page that displays it.

## 4. Hosting cost (MVP)

I could not parse current Hetzner prices from their page (cookie-wrapped, JS) [?] - `07-architecture-legal-hetzner.txt` is empty. Figures below are my **estimates from memory, not verified**; confirm before budgeting.

| Item | Estimate [?] | Grows with |
|---|---|---|
| 1 small VPS (2 vCPU / 4 GB), EU | ~EUR 5-8/month | Users, WebSocket count |
| Object storage 100 GB + egress | ~EUR 5/month, or R2 (no egress fee) | Imagery volume (COG/PMTiles), audio clips |
| Domain, DNS | ~EUR 1/month | - |
| Decode worker | Same VPS for APT/LRPT; a 2nd box (~EUR 10-20) if you decode HRPT or many passes | Passes per day |
| Relay bandwidth | Opus 64 kbit/s x listeners; 100 concurrent = 6.4 Mbit/s | Concurrent live listeners (the main scaling cost) |

Rule: the globe (static assets + a cached JSON snapshot behind a CDN) scales almost free; **live listening and decoding are the cost drivers**, so cap them first.

## 5. Funding (EU/Polish developer)

| Source | Status today | Source |
|---|---|---|
| NLnet general open call | **Next deadline January 3, 2027, 12:00 CET.** Grants EUR 5,000-50,000 for a first grant; "Software, hardware and content must be released under open licences"; EU-supported funds need "a strong European dimension" (Poland is Horizon-eligible); "Proposals and projects should be made by humans, not AI" with a Generative AI policy and disclosure field [V] | https://nlnet.nl/propose/ (`07-architecture-legal-nlnet-propose.txt`) |
| NGI Zero Commons Fund | **Closed**: "The thirteenth and final call ... closed on June 1st 2026" [V] | https://nlnet.nl/commonsfund/ (`07-architecture-legal-nlnet-commons.txt`) |
| ESA, Libre Space Foundation, AMSAT | Not checked today [?]; ESA programmes (e.g. education/Business Incubation) and LSF grants must be looked up; treat as unknown | - |

Practical: the Jan 3 deadline is ~12 days away. Proposal form needs a short summary, budget breakdown, comparison with other efforts and ecosystem engagement. Having a deployed MVP and a forum thread with LSF replies strengthens the "ecosystem" answer. Note the AI policy: write the proposal text yourself.

## 6. Licence

| Component | Licence | Source |
|---|---|---|
| satnogs-network, -db, -client, -decoders | AGPL-3.0 | `LICENSE` files at gitlab.com/librespacefoundation/satnogs/* [V] (`01-satnogs-data-software-licences.txt`) |
| gr-satnogs | GPL-3.0 | same [V] |
| SatDump, gr-satellites | GPL-3.0 | raw LICENSE [V] (`07-architecture-legal-upstream-licences.txt`) |
| OpenWebRX | AGPL-3.0 | same [V] |
| titiler | MIT | same [V] |
| CesiumJS | Apache-2.0 | same [V] |
| MapLibre GL JS | BSD-style | same [V] |
| PMTiles (reference impls) | BSD-3; the spec has a separate licence | same [V] |
| SatNOGS data | CC BY-SA (Network "Creative Commons Atribution-Share Alike"; DB 4.0) | network.satnogs.org/about, db.satnogs.org/about [V] (`01-satnogs-data-network-about.txt`) |

**Recommendation: AGPL-3.0 for your server code and node agent.** Reasons: it is compatible with everything above (GPL-3.0 and AGPL-3.0 combine under GPLv3 section 13), it matches the SatNOGS ecosystem, and it stops closed SaaS forks of a community project. Keep GPL tools (SatDump, gr-satellites) as separate processes invoked via CLI/container to avoid derivative-work arguments. CC BY-SA applies to *data extracts you redistribute*: the share-alike clause means a public dump of derived SatNOGS-based data should be CC BY-SA; your own code is not covered, but put attribution and licence in the API responses/docs. Open question: whether CC BY-SA on derived overlay products (decoded images combined with other data) is acceptable to you [?] - get a lawyer or LSF opinion if you plan commercial use.

## 7. Roadmap

**MVP (2 weeks) - "Globe + catalogue"** (the owner's choice in the session)
1. Ingest: SatNOGS DB satellites/transmitters, CelesTrak GP, Network stations (hourly). Postgres.
2. Globe with satellites (SGP4 in a Web Worker) and station markers; click shows what each station/satellite can provide (modes, frequencies).
3. Attribution page, rate-limited API, no live features, no accounts.
4. Forum introduction post and NLnet proposal.

**v1 (2-3 months)**: deep-link "listen live" via existing OpenWebRX/KiwiSDR; weather pass overlay (APT/LRPT via SatDump, PMTiles); optional node agent (audio only, reverse WebSocket); recent decoded messages feed (read-only, public data such as APRS-IS/TinyGS, with legal review).

**Cut for now**: IQ relay, HRPT from third-party nodes, Meshtastic bridging, any transmit capability, user accounts beyond node owners, mobile app, 3D satellite models.

## 8. Top 10 risks

| # | Risk | Mitigation |
|---|---|---|
| 1 | Upstream throttles/blocks you (429 seen after ~8 requests) | Cache, hourly station poll, authenticated token, descriptive UA, tell LSF before launch |
| 2 | Live listening collides with SatNOGS observations | Observations win; agent yields; owner-set windows; agree rule with LSF |
| 3 | Legal: relaying content from radio services (interception/disclosure laws; see 05 for statute extracts e.g. 47 USC 605 and UK WTA s48) | Receive only amateur/public beacons; no message display for non-public services; takedown; legal review [?] |
| 4 | Displaying someone's message/SOS: privacy, false alarms, liability | Do not present as an emergency service; show public-protocol data only (e.g. APRS-IS); disclaimer; no alerting |
| 5 | Owner security: agent compromises their LAN | Outbound-only, audio-only, no shell, signed images, open source, revocation |
| 6 | Cost blow-up from live audio | Per-node and global listener caps, no IQ, idle timeouts |
| 7 | Upstream API/schema changes (this field changed a lot in 2024-26) | Adapter layer, contract tests against live schema, stale-data banner |
| 8 | Duplicating existing projects / community friction | Forum post first, compare with overwatch/others, contribute upstream |
| 9 | CC BY-SA/AGPL compliance mistakes | Attribution everywhere, AGPL repo, keep GPL tools as separate processes |
| 10 | One-person bus factor / scope creep | Strict phase gates, modules behind flags, document everything |

## Could not retrieve
- Hetzner / R2 / Backblaze current prices: https://www.hetzner.com/cloud/ (JS/cookie wall, nothing parsed).
- SatNOGS wiki Contribute page body: https://wiki.satnogs.org/Contribute (only title read).
- Replies in forum thread https://community.libre.space/t/6413 (only first post read).
- ESA and AMSAT/LSF current open calls (not searched).
- GitHub repo-licence API (rate-limited/empty); replaced by raw `LICENSE` files.

## Open questions for the owner
1. Will you ask LSF for an official "station opted in to live listening" flag, or run your own opt-in registry?
2. Is audio-only (Opus) enough for v1, or do you need waterfall/IQ for HRPT? (HRPT likely needs stations with the right dish; see 03.)
3. Are you willing to apply to NLnet by Jan 3 2027 (needs open licence, your own text, EUR 5k-50k budget)?
4. Message display: public APRS-IS/TinyGS data only, or decoded uplink content from RF? (legal weight is very different)
5. Is AGPL-3.0 acceptable for the whole project?
6. Project name (OpenSpace clashes with openspaceproject.com; see 04).
7. Who hosts long term: you, a foundation (LSF?), or community donations?

## Risks / blockers
- Legal: interception and disclosure rules differ by country; radio-amateur licensing for any node that also transmits; GDPR if you store callsigns/locations/messages.
- Technical: SDR sharing with scheduled observations is unsolved publicly [?]; decoders for HRPT need hardware many nodes lack.
- Community: perceived competition with SatNOGS and the existing globe project; dependence on a volunteer-run API.
