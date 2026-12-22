# 05 - "Someone talks to a satellite, show their message"

Date of research: 2026-12-22. Evidence directory: `research/evidence/05-uplink-messages-*`.
Tags: [V] seen at the source today, [S] secondary source only, [?] not confirmed.

## 1. What is technically receivable

A SatNOGS node hears a satellite **downlink**. It hears the person who talks to the satellite only if the satellite re-transmits that person's signal. Anyone under the satellite footprint hears the re-transmission, not only nodes near the uplinker. The uplinker's own signal is heard directly only by a node within line of sight of the uplinker. For a LEO satellite that means a few tens of km at best, so it is not useful here.

So "messages" can only come from systems that **relay**. Candidates, with status checked on 2026-12-22 against the SatNOGS DB (`https://db.satnogs.org/api/satellites/`, `.../api/transmitters/?satellite__norad_cat_id=N`):

| System | Relay type | Frequencies (DB) | Status today | Content type |
|---|---|---|---|---|
| ISS Columbus (NA1SS) | FM cross-band voice repeater | up 145.990 MHz (PL 67), down 437.800 | [V] ARISS page: "Currently in voice repeater mode ... 145.990 MHz up {PL 67} and 437.800 MHz down." Power down planned 2026-12-22 17:20 UTC for an EVA, power-up TBD | Voice. Occasional school contacts, general contacts "as their schedule allows" |
| ISS Zvezda (RS0ISS) | APRS digipeater | 437.825 MHz (DB also lists 145.825 as inactive) | [V] ARISS: "still in the process of troubleshooting and testing this radio. APRS is currently active on 437.825 MHz." | AX.25 text and position packets |
| SO-50 (NORAD 27607) | FM repeater | up 145.850 (CTCSS 67), down 436.795 | [?] DB entry "active" but last updated 2019-06; no operating evidence fetched | Voice |
| AO-91 (43017) | FM repeater | up 435.250, down 145.960 | DB "active", updated 2026-06-26 ("no CTCSS any longer"); [?] no independent operating proof | Voice |
| AO-92 (43137) | FM repeater | n/a | [V] SatNOGS: re-entered 2024-02-07. Drop it | - |
| PO-101 Diwata-2 (43678) | FM repeater | up 437.500, down 145.900 | DB "active", updated 2024-06-28; its AFSK transponder was marked inactive 2026-02-27 [?] | Voice |
| ASRTU-1 / AO-123 (61781) | FM transceiver | up 145.850, down 435.400 | DB "active", updated 2024-11 [?] | Voice |
| LilacSat-2 (40908) | FM transponder / APRS digi | FM transponder marked inactive 2025-10-31; APRS digi 144.390 flagged "active" but last updated 2019 | FM [V] inactive; APRS [?] | - |
| RS-44 (44909) | Linear SSB/CW transponder, inverting | up 145.935, down 435.610 | DB "active", updated 2026-04-06 [?] | Voice SSB, CW, digital |
| JO-97 (43803) | Linear U/V transponder | up 435.100, down 145.855 | DB "active"; SSB transponder entry updated 2026-06-27 [?] | SSB/CW |
| FO-29 (24278) | Linear V/U | up 145.900, down 435.800 | DB "active", entry updated 2019. Its digitalker was marked inactive on 2026-11-24 [?] | SSB/CW |
| GreenCube IO-117 (53106) | Store-and-forward / digipeater, MEO | 435.310 MHz, GMSK 1k2 AX.100 | DB "active", transmitter updated 2026-09-01 [?]; "Mode U PKT 1k2 GMSK" has uplink = downlink | Short digipeated packets |
| QO-100 Es'hail-2 (43700) | GEO narrowband and wideband transponder | up 2.400 GHz, down 10.489 GHz | [V] Satellite "in orbit" in DB. BATC runs public wideband and narrowband WebSDRs at `eshail.batc.org.uk` (Goonhilly, Cornwall) | SSB voice, CW, digimodes, Winlink |

[V] on the table values means "this is what the SatNOGS DB API returned". The DB `status: active` flag is a catalogue flag. It is not proof the transponder works. I did not get per-satellite observation history: the Network API ignored my `satellite__norad_cat_id` filter, so the result was void, and then the API throttled me for about an hour (see `...satnogs-observations-latest.txt`). **The real "is it alive" check must be done in the app by counting recent good observations, and by reading the AMSAT status page (`amsat.org/status`).** My calls to the AMSAT status API returned an empty list.

Sources: `https://www.ariss.org/current-status-of-iss-stations.html` (evidence `...ariss-status.txt`), SatNOGS DB (evidence `...satnogs-db-transmitters.txt`), `https://eshail.batc.org.uk/wb/` and `/nb/`.

**QO-100 caveat.** Its footprint is a fixed disc over Africa, Europe, Middle East and Asia, so only a node there is useful [S]. The WebSDR is run by BATC, so you embed or link to it. It is not SatNOGS data.

**LoRa satellites with user uplink.** SatNOGS DB lists Norby, Norby-2/3 and many FossaSat-2E* satellites as in orbit, and many FossaSat-1B/2/FEROX/2E1-2E12 as re-entered [V]. TinyGS README: "an open network of Ground Stations ... to receive and operate LoRa satellites, weather probes and other flying objects" and "All data packets received by the community in real time" at `tinygs.com/packets`. The README also says "we are developing an API to access data" [V], and `api.tinygs.com/v2/stations` returned 404. Whether any of these satellites relays arbitrary user text is [?]. Most LoRa sats seen in this ecosystem send telemetry and sensor packets. I found no evidence of user messages. TinyGS licence could not be confirmed (repo moved; raw LICENSE returned 404).

## 2. Existing feeds that already publish messages

| Feed | What it gives | Access terms seen |
|---|---|---|
| APRS-IS | Real-time stream of APRS packets, including ISS digipeats. Server-side filters: `r/lat/lon/dist`, prefix, budlist, object filters | [V] `aprs-is.net`: "Only verified (valid passcode) clients may send data to APRS-IS"; read-only clients use passcode -1. A filter for ISS packets must be built from callsign/path (budlist `RS0ISS`, `NA1SS`, or path "via ARISS"). I did not verify the exact path strings [?] |
| aprs.fi API | Query by callsign, location, messages (`what=msg`) | [V] `aprs.fi/page/api`: "The application may only request data when it is actively needed by the end-user. Do not preload, pre-cache, or collect" data; each user should get their own API key. **A global ISS map built on it is a poor fit.** Use APRS-IS directly |
| SatNOGS DB telemetry/frames | Decoded frames from satellites, including AX.25 with callsigns (IO-117, digipeaters) | Public API, no key needed for reads; throttled (I hit it) |
| TinyGS packets | LoRa packets from community nodes | Web page only; no API yet [V] |
| ARISS / AMSAT status | Human-reported status | Web |

Your own SatNOGS nodes (or ones whose owners opt in) can run a decoder and push frames to your server, which is cleaner than scraping.

## 3. Voice: speech-to-text and callsign extraction

I found no published attempt. An arXiv search for "amateur radio" with "speech recognition", and for "satellite" with "callsign", returned no results (`...arxiv-stt.txt`). My Semantic Scholar call was rate limited. Treat "published attempts: none found, search was shallow" as the honest state [?].

Technical expectation without evidence [?]: FM satellite audio is narrowband, noisy, Doppler-shifted (corrected by the SatNOGS client), and often has several overlapping users on one repeater. Expect unreliable text. Callsigns are spoken in phonetic alphabets, which a constrained recogniser could exploit. This needs a prototype with real SatNOGS audio before promising anything. SatNOGS audio recordings exist per observation, but SO-50/AO-91 audio would be a test set only after you confirm which are alive.

## 4. Distress signals

I could not retrieve first-party guidance on what amateurs should do on hearing a distress call. Only the following was verified.

- Cospas-Sarsat system, [V] from `cospas-sarsat.int`: beacons (ELT, EPIRB, PLB) are detected by satellites in LEO, GEO and MEO; "ground receiving stations, referred to as Local Users Terminals (LUTs)" generate alerts; "Mission Control Centers (MCCs) ... forward them to Rescue Coordination Centers (RCCs)". The alert path ends at RCCs. The public is not in the loop.
- Open-source decoder exists: `github.com/moricef/dec406` decodes first and second generation 406 MHz beacons from SDR. The README says it was validated on "CNES system/calibration beacons" and "the 1544 MHz MEOSAR downlink" [V]. Real operational beacons are a different matter: legality of decoding them is not settled by this source.
- 47 USC 605 (see section 5) explicitly carves out transmissions "which relate to ... persons in distress" [V]. That protects reception and use in the US. It does not say publication is responsible.
- 121.5 MHz homing, AIS-SART, DSC on ch70 (VHF): I did not fetch sources. Keep them [?]. For nodes on the ground these are terrestrial signals, outside the satellite scope, and need national regulator rules.
- Iridium / Garmin inReach SOS: not receivable. [?] no source fetched, but they travel on commercial links that you cannot decode legally.

## 5. Law: publishing received radio content

| Instrument | Text (verbatim, evidence file) | Effect for this app |
|---|---|---|
| ITU Radio Regulations 2024 ed., Art. 17 [V] (`...itu-rr-art17-art25.txt`, p.261) | "17.2 a) the unauthorized interception of radiocommunications not intended for the general use of the public; 17.3 b) the divulgence of the contents, simple disclosure of the existence, publication or any use whatever, without authorization of information of any nature whatever obtained by the interception of the radiocommunications mentioned in No. 17.2." | Obliges states, not individuals. The ban covers only signals "not intended for the general use of the public" |
| ITU RR Art. 25.2A [V] | "Transmissions between amateur stations of different countries shall not be encoded for the purpose of obscuring their meaning, except for control signals ..." | Amateur traffic is meant to be readable by anyone. This supports displaying it |
| 47 USC 605 [V] (`...law-47usc605.txt`) | "This section shall not apply to the receiving, divulging, publishing, or utilizing the contents of any radio communication which is transmitted by any station for the use of the general public, which relates to ships, aircraft, vehicles, or persons in distress, or which is transmitted by an amateur radio station operator or by a citizens band radio operator" | In the US, amateur traffic and distress traffic are exempt. This is from the Cornell LII page, which prints the 1982 amendment note |
| UK Wireless Telegraphy Act 2006 s.48 [V] (`...law-uk-wta-s48.txt`) | "A person commits an offence if, without lawful authority - (a) he uses wireless telegraphy apparatus with intent to obtain information as to the contents, sender or addressee of a message ... of which neither he nor a person on whose behalf he is acting is an intended recipient, or (b) he discloses information as to the contents, sender or addressee of such a message." | **Fetched text has no amateur or public-broadcast exception.** Whether a CQ call or a repeater transmission has "intended recipients" among all listeners is an interpretation question. Needs a UK lawyer or an Ofcom statement [?] |
| Poland, Prawo komunikacji elektronicznej, Dz.U. 2024 poz. 1221 [V] (`...law-pl-pke.txt`) | Art. 387 ust. 3: "Osoba, ktora korzystajac z urzadzenia radiowego lub koncowego, zapoznala sie z komunikatem elektronicznym dla niej nieprzeznaczonym, jest obowiazana do zachowania tajemnicy komunikacji elektronicznej. Przepisy art. 386 ust. 3 i 4 stosuje sie odpowiednio." Art. 386 ust. 4: the secrecy rules do not apply "do informacji ze swojej istoty jawnych, z przeznaczenia publicznych ..." | A person who hears a message not meant for them via a radio device must keep it secret, except for information "by its nature open, public by purpose". Amateur calls and APRS beacons plausibly qualify as public by purpose. A private QSO between two named people is less clear. I did not check the criminal penalty provision |
| EU ePrivacy Directive 2002/58/EC Art. 5(1) | EUR-Lex fetch returned an empty challenge page | [?] not verified |
| GDPR Art. 4(1) [V] (`...gdpr.txt`) | "personal data means any information relating to an identified or identifiable natural person ... in particular by reference to an identifier such as a name, an identification number, location data, an online identifier" | A callsign plus a position is personal data. The household exemption (Art. 2(2)(c), "purely personal or household activity") does not cover a public website |

Practical reading, flagged as my analysis and not legal advice: amateur-service and APRS content is designed to be public and has explicit exemption in the US and a "public by purpose" carve-out in Poland. The UK text is the unclear one. Anything that is not clearly intended for the public (commercial, government, aircraft, private data links, encrypted) must not be shown.

Callsign privacy. Callsigns resolve to names and often home addresses through national registers or callbooks. I did not fetch a register. Do not add a callsign lookup. Show the callsign exactly as heard, which the operator broadcast on purpose (RR 25.9: amateur stations "shall transmit their call sign at short intervals"). APRS position reports can reveal home location; many are fixed stations.

## 6. Recommendation

**Show:**
- A "who is on the satellite right now" ticker for amateur-service relays only (FM repeater passes, linear transponders, ISS APRS/digipeat, IO-117 frames, QO-100 via the BATC WebSDR link), with timestamp, satellite, frequency, which node heard it.
- Decoded text frames (APRS comments, AX.25 text) and callsigns as transmitted.
- For voice: a live audio stream or SatNOGS recording link from the node, and later an optional machine transcript labelled "automatic, unreliable".
- Positions only for objects that are the satellite or ISS, or fixed with coarse rounding (1 decimal, ~10 km) for ground stations.

**Do not show or do:**
- Anything outside the amateur service or public broadcast (no aircraft, no AIS or DSC content, no commercial or government links, no decryption, no private calls).
- Hex IDs or positions decoded from Cospas-Sarsat beacons. Legality is not established by anything I read, a false or test alert can cause harm, and the official route is the RCC. If a user's node hears something that looks like a distress call, the app should show a fixed message telling them to contact the local RCC or emergency number, and should not publish a map pin.
- Callsign-to-name or address lookups.
- Retention beyond a short window (suggest 24-72 h) for position-bearing packets. Provide a takedown form keyed on callsign.
- A promise of an "SOS detector" in the product text.

## Could not retrieve

- Per-satellite SatNOGS observation history (API throttled: `https://network.satnogs.org/api/observations/`). The throttle message was: "Request was throttled. Expected available in 3377 seconds."
- AMSAT live status data: `https://www.amsat.org/status/api/v1/sat_info.php` returned `[]`.
- ISAP Polish page and EUR-Lex (blocked by bot protection). The Polish text was obtained from `dziennikustaw.gov.pl` instead.
- ePrivacy Directive text: `https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32002L0058`.
- Cospas-Sarsat beacon regulations page (404): `https://www.cospas-sarsat.int/en/beacons-pro/beacon-regulations-pro`. No official guidance on public display of beacon data.
- Any 121.5 MHz, AIS-SART, DSC source; any amateur-satellite STT paper; TinyGS data API (does not exist per README); Norby and FossaSat uplink documentation; IARU or AMSAT guidance on distress heard via satellite.

## Open questions for the owner

1. Is the project limited to the amateur satellite service, or do you also want weather, ISS crew and other downlinks in the "message" ticker?
2. Which jurisdiction will the server be hosted in and who is the legal operator (private person, association)? This decides whether UK s.48 or Polish Art. 387 matter most.
3. Do you accept a position-free first version (callsign, text, time, satellite only)?
4. Are you willing to pay for a legal opinion on voice transcription of amateur QSOs?
5. Should distress-looking traffic be hidden, flagged for a moderator, or forwarded automatically to a national emergency contact?

## Risks / blockers

- Legal: UK text has no amateur exemption; Poland's carve-out depends on "public by purpose"; GDPR applies to callsign plus position on a public site.
- Technical: satellites relay only in a short pass window; many "active" catalogue entries are stale (SO-50 data dates from 2019); ISS equipment goes off for EVAs and is "still being tested" per ARISS.
- Data access: aprs.fi forbids bulk caching and wants per-user keys; SatNOGS Network API throttles hard (I was throttled after about 20 calls); TinyGS has no data API.
- Community: operators may object to being displayed with position. A distress mistake (test beacon shown as live) would be reputational and possibly criminal.
- Speech-to-text on noisy FM is unproven; no published result found.
