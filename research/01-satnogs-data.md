# 01 - What SatNOGS actually offers (measured 2026-12-22)

Tags: [V] seen at the source today, [S] secondary only, [?] not confirmed.
Evidence files are in `/home/adam/ŻYCIE/OpenSpace/research/evidence/` with prefix `01-satnogs-data-`; short names below omit the prefix. "UA" in all requests was a generic browser-style string, no account, no token.

## 1. Headline numbers

| Item | Today | Source / evidence |
|---|---|---|
| Ground stations registered | 4,646 [V] | `https://network.satnogs.org/api/stations/?format=json` (one 3.6 MB response, not paginated) -> `network-stations.txt` |
| Stations Online / Testing / Offline | 314 / 45 / 4,287 [V] | same (corrected by fact-check 2026-12-22, minor drift of a few stations since the first fetch, same order of magnitude: https://network.satnogs.org/api/stations/?format=json) |
| Stations with 0 antennas listed | 479 [V] | same |
| Satellites in DB | 2,900; 1,710 "in orbit", 1,146 "re-entered", 43 "future", 1 "launch failed" [V] | `https://db.satnogs.org/api/satellites/?format=json` |
| Transmitters in DB | 5,224; 2,924 `active`, 2,300 `inactive` [V] | `https://db.satnogs.org/api/transmitters/?format=json` -> `db-transmitter-counts.txt` |
| Satellites that have >=1 active transmitter | 1,624 (of 2,742 with any transmitter) [V] | same |

Consequence for the app: only about 315 stations are usable right now, and 4,285 are dead entries. A globe that draws all 4,646 as "ground nodes" would be misleading; filter on `status`.

## 2. Do the owner's numbers hold?

Yes, exactly, for the **active** transmitter subset (status=active; the API's `alive` flag is identical to `status=="active"`, 2,924 each) [V]. Same endpoint, `db-transmitter-counts.txt`.

| Service (active) | Owner | Today | | Mode (active) | Owner | Today |
|---|---|---|---|---|---|---|
| Unknown | 2,191 | 2,191 | | FM | 1,069 | 1,069 |
| Amateur | 386 | 386 | | BPSK | 370 | 370 |
| Meteorological | 86 | 86 | | FSK | 196 | 196 |
| Space Operation | 81 | 81 | | CW | 180 | 180 |
| Earth Exploration | 41 | 41 | | GMSK | 164 | 164 |
| Space Research | 39 | 39 | | GFSK | 149 | 149 |
| Mobile | 37 | 37 | | LoRa | 112 | 112 |
| Radionavigation | 18 | 18 | | AFSK | 65 | 65 |
| Radiolocation / Inter-sat / Maritime / Aeronautical | 15/12/11/6 | 15/12/11/6 | | SSTV | 22 | 22 |
| | | | | DVB-S2 | 14 | 14 |

Totals the owner did not have: 2,924 active transmitters; modes also include `UNKNOWN` 133, `FSK AX.100 Mode 5` 88, `GMSK USP` 80, QPSK 47, BPSK PMT-A3 26, LRPT 14, HRPT 11, AHRPT 9 [V]. Counting all 5,224 (including inactive) gives much larger numbers (Unknown 3,663, Amateur 1,080, FM 1,527), so "total" must be defined as active.

Caveats [V]: "Unknown" service is 75% of active transmitters, so a service-based filter hides most CubeSat telemetry. "Mode" is the SatNOGS RF mode, not a payload type; it says how to demodulate, not what data is inside.

## 3. Weather-imagery modes (relevant to the overlay idea)

From `weather-modes.txt` (active transmitters on satellites with status "in orbit") [V]:

| Mode | Active tx | Satellites |
|---|---|---|
| APT | **0** | all 10 APT entries (NOAA 9/15/18/19, NOAA-2, TIROS-N) are `inactive`; NOAA 18 entry last updated 2026-11-24 |
| LRPT | 14 | METEOR M-1, M-2, M2-3, M2-4, METOP-A |
| HRPT | 11 | NOAA 9/15/18/19, METEOR M-1/M-2/M-2-2/M2-4, FengYun-1D, NOAA-2 |
| AHRPT | 9 | METOP-A/B/C, FengYun 3C/D/E/F |
| SSTV | 22 (20 on in-orbit) | ISS, Tianhe, several CubeSats |
| DVB-S2 | 14 | ISS, Colibri-S, Lobachevsky and others |

Important: the DB shows no active APT. Whether NOAA APT is really off is not established by this data alone [?]; the DB could simply be behind. Verify against NOAA before designing an APT mode. LRPT/HRPT entries still marked active may also be stale (METOP-A and METEOR M-1/M-2 listed as active is suspicious [?]). SatNOGS transmitter records are crowd-sourced; treat them as hints.

## 4. Network API (observations, stations, jobs)

Base `https://network.satnogs.org/api/`. Schema page `/api/schema/` returns 404 [V]; the DB one works (below).

**Stations** fields [V, `network-stations.txt`]: `id, name, lat, lng, altitude, qthlocator, antenna[] {frequency, frequency_max, band, antenna_type}, min_horizon, min_culmination, last_seen, observations, future_observations, description, client_version, target_utilization, image, success_rate, owner (username), is_connected, is_available, testing, status`. Useful for the globe: position, bands, status, success rate, antenna. `owner` is a public username, so treat it as personal data when republishing. Latest `last_seen` was 2026-12-22T17:58Z, so the field is live.

**Observations** fields [V, `network-observations.txt`]: `id, start, end, ground_station, norad_cat_id, transmitter (uuid), payload (audio URL), waterfall (image URL), demoddata[] (decoded-frame URLs), archive_url, status (future/good/bad/failed/unknown), waterfall_status, rise_azimuth, set_azimuth, max_altitude, tle0-2, observation_frequency, transmitter_mode, transmitter_baud`. Filters I used: `status`, `ground_station`, `norad_cat_id`. Pagination is **cursor-based via the `Link: rel="next"` header, 25 per page**; the old `page=` parameter returns 400 (source: `views.py`, `network-schedule-perms.txt`).

**Artifacts that exist** [V]: audio (`payload`, OGG), waterfall PNG, decoded frames (`demoddata`, files on `s3.eu-central-1.wasabisys.com/satnogs-network/data_obs/...`). No images decoded from APT/LRPT appear in the Network observation record; that would be your own processing of the audio/IQ. [?] whether any station uploads decoded weather images: the DB schema has an `/api/artifacts/` endpoint (file-format objects per observation) which I did not sample (it requires a token, see below).

**Freshness [V]**: at 18:48 UTC, observations that had ended 18:44-18:48 were already listed as `good` with audio, waterfall and frames. One observation still marked `future` (ends 18:48:37) already carried a decoded frame stamped 18:46:05. The client uploads on a timer: `SATNOGS_NETWORK_API_POST_INTERVAL` default 180 s and job poll `QUERY_INTERVAL` 60 s (`client-settings.txt`, from satnogs-client `settings.py`). So decoded frames arrive during the pass with a lag of up to about 3 minutes, audio/waterfall within a few minutes after the end. Many older observations stay `unknown` (not vetted) [V].

**Rate limits [V]**: anonymous `GET /observations/` is limited to **60/hour**, authenticated 240/hour, anonymous stations 256/hour (`network-throttle-settings.txt`, source `network/settings.py`). I hit the limit after about 8 requests: `HTTP 429, {"detail":"Request was throttled. Expected available in 3365 seconds."}` (`network-throttle.txt`). Implication: an app cannot poll observations per user; it needs one backend poller with a token and a cache. The stations list is cached (`cache-control: max-age=3600`).

**Jobs** (`/api/jobs/`) is what each station client polls for its own future observations; read-only [V] (`views.py`).

## 5. Can a third-party app schedule observations?

[V] from source and wiki, not tested live (scheduling would change the network).
- `POST /api/observations/` takes a list of observations; it needs a token (`TokenAuthentication`) and passes `StationOwnerPermission` -> `has_schedule_perms(user)`, true only for Moderators, Operators, superusers, or any user who owns a connected station (`network-schedule-perms.txt`).
- Wiki permission matrix (`wiki-permissions.txt`, https://wiki.satnogs.org/Operation): a station owner whose own station is "Online, Available & Non-testing" may schedule on **all online and available stations**; an owner of a testing or unavailable station may schedule only on their own stations.
- Errors on conflicts (overlap, scheduling_limit, constraint_failed) return 409; no TLE returns 501.
- So: a normal visitor cannot schedule. Your app would have to run a service account that is a station owner (or an Operator), and schedule on behalf of users within quotas. Scheduled observations are public.

## 6. Live streaming during a pass

No official live audio or IQ stream to the web was found [V for the client source; [?] absence of unofficial tools]. The client only uploads files (`post_data()` in `scheduler/tasks.py`). Its settings include optional `UDP_DUMP_HOST/PORT` and `ENABLE_IQ_DUMP` (`client-settings.txt`), i.e. a station owner can send raw samples to a host they choose. That is the hook for the owner's "connect to someone's node" idea, but it is a per-station opt-in and not part of the SatNOGS Network. Anything beyond the artifacts is a new design (own agent on the station, WebRTC/WebSocket relay).

## 7. DB API

Base `https://db.satnogs.org/api/`. Schema is OpenAPI at `/api/schema/` [V]; paths: artifacts, asids, decoded_frame, modes, optical-observations, orbital, satellite-data, satellites, telemetry, tle, transmitter-params-schemas, transmitters (`db-api-paths.txt`).
- **Anonymous works** for `transmitters`, `satellites`, `tle` (ISS TLE epoch 26356.41, updated 2026-12-22T16:47Z, source Space-Track) [V, `db-tle-telemetry.txt`].
- **`/api/telemetry/` returned 401 "Authentication credentials were not provided."** [V]. A token (free account) is needed for decoded telemetry.
- Transmitter fields: `uuid, description, alive, status, service, mode, uplink_low/high, downlink_low/high, drift, baud, invert, sat_id, norad_cat_id, iaru_coordination, itu_notification, frequency_violation, unconfirmed, citation, params, updated`.
- `/api/transmitters/` returned all 5,224 in one 4 MB response with no pagination [V]. I saw no throttle on DB in six requests; its limits are [?] undocumented.

## 8. Licences and what they mean

| Item | Licence | Source |
|---|---|---|
| satnogs-network, satnogs-db, satnogs-client, satnogs-decoders | AGPL-3.0 [V] | `LICENSE` in `https://gitlab.com/librespacefoundation/satnogs/<repo>` |
| gr-satnogs | GPL-3.0 [V] | same |
| Network observation data | CC BY-SA ("all data are distributed freely under the Creative Commons Atribution-Share Alike license") [V] | `https://network.satnogs.org/about/` (`network-about.txt`) |
| DB data | CC BY-SA 4.0 ("All data are public and freely distributed under the Creative Commons Atribution-Share Alike v4.0 license") [V] | `https://db.satnogs.org/about` |

Implications [my reading, not legal advice]: (a) calling the APIs creates no AGPL obligation for your code; copying or linking satnogs-db/network/decoders code into your server would make your network service AGPL (source offered to users). (b) CC BY-SA means attribute and share-alike for any redistributed database extract or derived dataset, including a mirrored cache. Decide up front whether OpenSpace's own data is CC BY-SA. (c) The GitHub repos are archived (last push 2018); development is on GitLab [V, GitHub API].

## 9. Decoders and dashboards

- satnogs-decoders has 175 tree entries under `ksy/` (Kaitai Struct definitions) [V, GitLab API `x-total: 175`].
- In DB, **227 of 2,900** satellites (99 in orbit) reference at least one decoder, 168 distinct decoders; **96 of 1,624** satellites with active transmitters do [V, `sats-telemetry-coverage.txt`]. Most-reused: `ax25monitor` 17, `geoscan` 13, `sputnixusp` 7. So named-field telemetry exists for roughly 6% of the active fleet; the rest is raw frames.
- `https://dashboard.satnogs.org` answers 200 [V]; I did not inspect which panels exist [?]. Telemetry in dashboards depends on the same decoders.
- Satellite `reception_status` is "Unknown" for 2,884 of 2,900 [V], so the DB cannot tell you which satellites are really receivable today; use recent observation statuses instead.

## Could not retrieve
- `https://network.satnogs.org/api/schema/` (404). Use the source in GitLab.
- `https://db.satnogs.org/api/` and `network.satnogs.org/api/` landing pages returned only a stub.
- Artifacts endpoint and telemetry content (token needed; no account created).
- Observation freshness beyond one page: Network API throttled me at 60/hour, so the delay estimate above rests on one sample.
- dashboard.satnogs.org panel list; any evidence of Meshtastic links (covered by another topic).

## Open questions for the owner
1. Will you create a SatNOGS account and token (and a station) for a backend service account? Needed for telemetry, artifacts and scheduling.
2. Is OpenSpace data to be released CC BY-SA, and is AGPL for the whole project acceptable?
3. Show only ~315 online stations or also the dead ones as history?
4. Is "live" acceptable at 1-3 minute lag (SatNOGS-only) or do you need true real-time, which requires your own station agent?
5. Which weather modes matter given no active APT in the DB: LRPT, HRPT, AHRPT only?

## Risks / blockers
- Network API 60 requests/hour anonymous: needs a caching backend; scraping is not allowed in practice.
- AGPL contamination if you reuse SatNOGS server code.
- Station owners' usernames and exact coordinates are public in the API; republishing is legal under CC BY-SA but still a privacy decision.
- DB data is crowd-sourced and stale in places (APT, old Meteor entries); show "last verified" dates.
- No official live-stream path; scheduling is limited to station owners and operators and the community may object to automated scheduling load.
- Telemetry decoding covers about 6% of active satellites.
