# Pipeline: recordings to `web/data/comms.json` (23 Dec 2026)

`comms/pipeline.py` runs every interpreter over the recordings in `data/fixtures/index.json` and writes the file the
Communications feed reads. `docs/comms-format.md` sets the format and governs where this text differs.

**Result on the 26 fixtures: 146 events, 56 with text. Morse from strong beacons is good, voice is not good enough to
publish unread, and nobody has listened to any of the recordings.**

## Run

```
python3 -m comms.pipeline                         # all fixtures -> web/data/comms.json
python3 -m comms.pipeline --no-cache              # rerun every interpreter instead of using data/pipeline/cache/
python3 -m comms.pipeline --only 15701964 --out /tmp/x.json
python3 -m comms.pipeline --fetch-frames 20       # also download missing frame files from SatNOGS storage (max 40)
python3 -m comms.pipeline --list web/data/comms.json [--mask]     # events as a table
python3 -m comms.pipeline --public web/data/comms.sample.json     # the copy that is published
```

The pipeline needs only the Python 3.12 standard library, so it has no venv. A first run took 3 min 40 s, a cached one
0.4 s. The exit code is 1 when something was skipped; the reasons are on stderr and in `data/pipeline/report.json`, which
also keeps the rejected Morse readings and SatNOGS's own CW text for comparison.

## New recordings, once an hour

`tools/update.sh` does one round: refresh the catalogue, download new recordings (`comms/fetch.py`), interpret them, write the feed and
its publishable copy. `comms/fetch.py` asks about 15 times per round (the limit is 240 an hour with a token, 60 without), takes voice
repeaters first, at most two recordings per pass, and deletes recordings after 7 days or above 3 GB; their events go with them. The
token in `~/.config/aoslos/satnogs_token` is sent to network.satnogs.org only.

First rounds, 24 Dec 2026: 33 recordings, 342 events, 77 with text, among them contacts through SO-50 heard by two stations.

## How the interpreters are called

| Module | How | Python |
|---|---|---|
| `activity`, `morse`, `speech` | their CLI, one process per recording | `AOSLOS_PY_<MODULE>`, else `.venvs/<module>/bin/python`, else the current one |
| `packets`, `callsigns`, `distress` | imported (standard library only) | the current one |

Nothing was missing or broken in this run. Rules the pipeline adds:

- **Two modules must agree.** A Morse or speech reading is kept only where the activity detector found a matching segment.
  This dropped 6 Morse readings, all meaningless (`CERE`, `O&`, `DTSE *` ...).
- **Whole files, not cut-outs.** Both decoders get the full recording, because they need the noise around a transmission.
- **Speech runs** on `voice` segments, and on voice repeaters also on `carrier` and `data` segments with 2 dB or more of
  quieting, as the activity builder asked. That second rule has produced no text so far, on these or the 8 extra recordings.
- **Morse under confidence 0.75** keeps its text but gets `"uncertain": true` and no callsigns. The help scan still runs on it.
- **Callsigns** are not taken from web addresses or from single letters in Morse. Before this rule the list contained
  `UT1WWW` (three times, from the XI-IV beacon's web address) and `IC37E`.
- **Frames.** A readable frame becomes a `packet` event with the time and length of the burst before it (file names lag the
  signal by about 4-6 s for packets). Binary frames turn their burst into one `data` event.
- **SatNOGS's decode of CW recordings is not an event**; it is the same Morse, read worse.
- **Coordinates in packets are replaced** by "(coordinates withheld)", since a station's position can be someone's home: the parser's
  own format, APRS (plain, compressed, Mic-E inside a relayed packet), NMEA sentences and decimal degrees. No fixture has a position.
- **Speech is always marked `"uncertain": true`**, whatever its confidence.
- **If an interpreter fails**, the finished feed stays as it is and the partial result goes to `comms.incomplete.json`.

**What is published.** The public page carries the full `comms.json`, including what people said, for 7 days (Adam, 24 Dec 2026);
`tools/publish.sh` attaches the site to a GitHub release, replaced each time, and the workflow `pages.yml` serves it; it does not go
through git, where replaced commits stay downloadable. Every six hours the workflow also drops messages older than 7 days. What people
asked to have removed is listed in `~/.config/aoslos/removed.json` (`observations`, `events`, `callsigns`) and stays out of downloads,
rebuilds and publishing. The repo itself gets only
`comms.sample.json`, made with `--public`: the same real events, without bare carriers, and without the text and callsigns of speech,
of Morse on voice and packet repeaters, and of every packet that is not known to be a satellite's own beacon.

## Differences from the format

- `conf` is `null` for packets. Nobody measured one, and a number would show up on the page as "confidence 100%".
- `snr_db` is `null` for the two frames where no burst was detected.
- Extra fields: `offset_s` (seconds into the recording), `wpm`, `uncertain`, `frames` (number of binary frames).
- `lang` is `"und"` for speech (the model does not say) and empty for the rest.
- `snr_db` is what the activity detector gives: noise quieting for FM, tone over noise for Morse. The two cannot be compared.

## How good is it

**Morse: good on strong beacons, useless on weak ones.** 48 events, 47 with text.

- 36 readings have confidence 0.75 or more. By eye, 22 of them look clean and 14 have at least one stray or wrong character
  (`MW0` for `00`, `KEWG` in the middle of a web address, `ACAEEEEE`). Clean does not mean verified: a wrong hex digit looks like a right one.
- The best evidence: two stations recorded the same XI-IV pass and three of the four lines both caught are identical;
  the fourth is the end of the web address, garbled at one station. KOSEN-1 and SEEDS II give the expected callsigns. SEEDS groups such as
  `007 000 000 7C3 750 88F 82C` also appear in SatNOGS's own decode.
- The 11 unsure readings are mostly junk. Some hold a true fragment (`JQ1YGU SE`, `CUTE 88`). XI-V and STARS gave nothing usable.
- All of it is automatic telemetry. No human Morse operator is in the set, and nothing says what the numbers mean.

**Voice: one sentence from seven voice-transmitter recordings.**

- The ISS sentence is probably right in substance: a station announcing that it listens on the ISS. The callsign is uncertain,
  because the model wrote two different versions in one line.
- The other 7 `voice` events on that pass have no text. Whether they are speech too weak to read or not speech at all is unknown.
- No voice was found in the three SO-50 recordings: two gave nothing at all, one only faint carriers.
- For a wider view I ran the 8 extra recordings the speech builder downloaded: 107 events, 25 `voice`, 14 with text, from
  3 recordings of 2 SO-50 passes. The result is in `data/pipeline/comms-extra.json`, not on the page. My reading: about 10 of the 14 show recognisable contact phrases (73, 59, JN36, a repeated
  callsign), while details, names and languages are often wrong. Clear nonsense scored 0.72-0.82 and a mostly garbled 28 s
  line 0.85, so **confidence does not separate right from wrong**. No callsign was extracted correctly there: the model writes the French prefix F5 as "Florida 5" or
  "Arena 5", and the single one extracted looks like a fragment. `docs/speech.md` has the summary per recording.

**Packets: 8 events, correct as far as the frames go.** SATURN's own clock in its three frames advances like our
event times to within a second, which supports the matching of frames to bursts. The CUTE-1.7 line came without any detected signal, but has the same layout as its Morse beacon.
Seven `data` events hold binary frames that nothing here reads.

**Calls for help: 0 flagged.** None is known to be in the recordings, so this shows only that there was no false alarm on
56 texts. Spoken and keyed test phrases are covered by the live builder and by unit tests here, not by real traffic.

**The feed is mostly noise.** 68 of 146 events are bare carriers, and 90 have no text. The page hides those two groups until asked. Many are telemetry the detector cannot name.

## Tests (run 23 Dec 2026)

```
python3 -m unittest tests.pipeline.test_pipeline                                   -> Ran 24 tests, OK
NODE_PATH=<dir with puppeteer-core> node tests/pipeline/page.js                    -> see tests/README.md
```

## Limits, not done

- No human check of any transcript, so there is no accuracy figure for voice.
- Every run rewrites the whole file. Event ids are made from recording, kind and start time, so they stay when other events change.
- The interpreters start anew for each recording; for many recordings use a persistent worker like `server/worker.py`.

## The published events with text

From `--list web/data/comms.json --mask`, newest first, all on 22 Dec 2026. The audio is at
`network.satnogs.org/observations/<number before the dash>`.

| Event | Time UTC, length | Satellite, station | Kind | Conf | SNR | Text |
|---|---|---|---|---|---|---|
| 15701500-m3232 | 21:15:22, 15.2 s | CUBESAT XI-V, berlin_ma_sat | morse | 0.63 | -5.7 | `XIV57DE6N MI E IE3O NED *` |
| 15701500-m1481 | 21:12:27, 19.7 s | CUBESAT XI-V, berlin_ma_sat | morse | 0.64 | -5.6 | `T H VJ20U 80*T47` |
| 15699829-d2853 | 20:50:57, 3.9 s | ASRTU-1, EA5WA Pobla Llarga | data |  | 1.9 | (3 binary frames) |
| 15699829-d2552 | 20:50:27, 3.9 s | ASRTU-1, EA5WA Pobla Llarga | data |  | 2.0 | (2 binary frames) |
| 15699829-d1948 | 20:49:26, 4.2 s | ASRTU-1, EA5WA Pobla Llarga | data |  | 1.8 | (3 binary frames) |
| 15699829-d1347 | 20:48:26, 3.9 s | ASRTU-1, EA5WA Pobla Llarga | data |  | 1.5 | (5 binary frames) |
| 15699829-d1045 | 20:47:56, 4.4 s | ASRTU-1, EA5WA Pobla Llarga | data |  | 1.4 | (6 binary frames) |
| 15699829-d743 | 20:47:26, 3.9 s | ASRTU-1, EA5WA Pobla Llarga | data |  | 2.0 | (3 binary frames) |
| 15708580-m2887 | 20:43:10, 19.2 s | SEEDS II, OdysseyFive | morse | 0.66 | -5.6 | `E PT*04 0004 42EME B AD IE` |
| 15708580-m2161 | 20:41:58, 68.7 s | SEEDS II, OdysseyFive | morse | 0.84 | 0.3 | `JQ1YGU SEEDS G4 348FE855 CE5 FFE E5C 07D 000 0C0 2AT * EID I C3 7 E 7 88B EES2A 11 0003 *` |
| 15708580-m1162 | 20:40:18, 96.6 s | SEEDS II, OdysseyFive | morse | 0.96 | 14.2 | `JQ1YGU SEEDS G4 348FE4C4 CED FFD 072 FD7 294 007 000 000 7C3 750 88F 82C 11 0003 0*02 0004 0004 42E6 6E 40 34` |
| 15708580-m400 | 20:39:02, 72.9 s | SEEDS II, OdysseyFive | morse | 0.95 | 13.7 | `E *I00 023 499 51C 000 E1E 7C6 751 892 82E 11 0003 0002 0004 0004 42E5 6E 40 70` |
| 15708580-m162 | 20:38:38, 14.1 s | SEEDS II, OdysseyFive | morse | 0.74 | -3.5 | `JQ1YGU SE D E M E A EI8` |
| 15708580-m11 | 20:38:23, 11.9 s | SEEDS II, OdysseyFive | morse | 0.89 | -2.4 | `O4 42E4 6E 40 34` |
| 15708579-m4551 | 20:15:52, 8.6 s | CUBESAT XI-IV, OdysseyFive | morse | 0.65 | -5.7 | `UT2* H OEEMAA` |
| 15708579-m3975 | 20:14:54, 24.1 s | CUBESAT XI-IV, OdysseyFive | morse | 0.90 | -1.0 | `UT1WWW.SPACE.T.U-TOKYO.ACAEEEEE` |
| 15708579-m3518 | 20:14:08, 13.6 s | CUBESAT XI-IV, OdysseyFive | morse | 0.74 | -2.3 | `UT68 58A92B` |
| 15708579-m3131 | 20:13:30, 6.8 s | CUBESAT XI-IV, OdysseyFive | morse | 0.98 | 2.4 | `UT5FFFFFF` |
| 15708579-m2721 | 20:12:49, 8.9 s | CUBESAT XI-IV, OdysseyFive | morse | 0.76 | -3.1 | `UT43740*T E` |
| 15708579-m2295 | 20:12:06, 11.5 s | CUBESAT XI-IV, OdysseyFive | morse | 0.95 | 1.4 | `UT3E0A8002DE I` |
| 15708579-m1850 | 20:11:22, 9.8 s | CUBESAT XI-IV, OdysseyFive | morse | 0.52 | -6.1 | `E UT2EGT* I E` |
| 15708579-m1264 | 20:10:23, 29.1 s | CUBESAT XI-IV, OdysseyFive | morse | 0.83 | -2.4 | `D UT1WWW.SPACE.T.U-TOKYO.AC.JP` |
| 15708579-m836 | 20:09:40, 14.1 s | CUBESAT XI-IV, OdysseyFive | morse | 0.95 | 0.3 | `UT68C9989A931` |
| 15708579-m449 | 20:09:01, 6.8 s | CUBESAT XI-IV, OdysseyFive | morse | 0.94 | -1.5 | `UT5FFFFFF` |
| 15708579-m30 | 20:08:19, 11.3 s | CUBESAT XI-IV, OdysseyFive | morse | 0.77 | -4.6 | `EEE UT436410M` |
| 15702542-p1879 | 20:00:24, 1.7 s | SATURN, EU1AEM | packet |  | 8.7 | `RS43S: 261222225850;U1BS=8047;U2BS=8000;U3BS=8000;IAB=192;ISUN=16;TCPU=29;T1AB=9;T2AB=9;T3AB=-1;T4AB=-1;TRF=-1;fBCK=1F;f1cd=0;f1sp=12;f2cd=3;f2sp=16` |
| 15702542-p680 | 19:58:24, 1.7 s | SATURN, EU1AEM | packet |  | 12.7 | `RS43S: 261222225650;U1BS=8047;U2BS=8000;U3BS=8000;IAB=192;ISUN=16;TCPU=29;T1AB=10;T2AB=10;T3AB=-1;T4AB=-1;TRF=-1;fBCK=1F;f1cd=0;f1sp=12;f2cd=3;f2sp=16` |
| 15702542-p81 | 19:57:25, 1.7 s | SATURN, EU1AEM | packet |  | 10.5 | `RS43S: 261222225550;U1BS=8047;U2BS=8000;U3BS=8000;IAB=192;ISUN=16;TCPU=29;T1AB=10;T2AB=10;T3AB=-1;T4AB=-1;TRF=-1;fBCK=1F;f1cd=0;f1sp=12;f2cd=3;f2sp=16` |
| 15714351-m3974 | 19:41:06, 12.3 s | KOSEN-1, GS ChNord VHF/UHF | morse | 0.95 | 1.6 | `S2 1E 00 00 00` |
| 15714351-m3626 | 19:40:31, 12.5 s | KOSEN-1, GS ChNord VHF/UHF | morse | 0.93 | 3.1 | `S1 5C 23 94 3C T I` |
| 15714351-m3274 | 19:39:56, 10.8 s | KOSEN-1, GS ChNord VHF/UHF | morse | 0.96 | 6.0 | `JR5YGJ KOSEN-1` |
| 15714351-m2904 | 19:39:19, 12.7 s | KOSEN-1, GS ChNord VHF/UHF | morse | 0.94 | 4.3 | `S2 1D 00 00 MW0` |
| 15714351-m2556 | 19:38:44, 10.5 s | KOSEN-1, GS ChNord VHF/UHF | morse | 0.97 | 4.9 | `S1 56 23 94 3C` |
| 15714351-m2204 | 19:38:09, 10.8 s | KOSEN-1, GS ChNord VHF/UHF | morse | 0.95 | 3.6 | `JR5YGJ KOSEN-1` |
| 15714351-m1834 | 19:37:32, 12.7 s | KOSEN-1, GS ChNord VHF/UHF | morse | 0.95 | 1.2 | `S2 1D 00 00 00` |
| 15714351-m1488 | 19:36:57, 10.2 s | KOSEN-1, GS ChNord VHF/UHF | morse | 0.78 | -3.8 | `S1 3D 23 94 3D` |
| 15714351-m1137 | 19:36:22, 10.8 s | KOSEN-1, GS ChNord VHF/UHF | morse | 0.76 | -4.1 | `JR5YGJ KOSEN-1` |
| 15714351-m768 | 19:35:45, 12.5 s | KOSEN-1, GS ChNord VHF/UHF | morse | 0.61 | -6.1 | `I2 W D TRE ES XET0 0 1` |
| 15701497-m2778 | 19:19:23, 9.4 s | STARS, berlin_ma_sat | morse | 0.71 | -5.2 | `T3 75 A0 FI E S EI` |
| 15701497-m2082 | 19:18:14, 13.5 s | STARS, berlin_ma_sat | morse | 0.67 | -5.1 | `I6 00 00 0T* MEE 1` |
| 15708571-m4260 | 19:01:22, 23.8 s | CUTE-1.7+APD II, OdysseyFive | morse | 0.56 | -5.7 | `CUTE 88 C E IT D F E M<SN> *TEI` |
| 15708571-m3059 | 18:59:22, 45.5 s | CUTE-1.7+APD II, OdysseyFive | morse | 0.92 | 0.4 | `CUTE 87 CC AA 90 3C 30 2D 85 4C 34 *` |
| 15708571-m1859 | 18:57:22, 45.5 s | CUTE-1.7+APD II, OdysseyFive | morse | 0.97 | 4.7 | `CUTE 87 CB AA 81 <SN> 30 2D 85 4F 30 17` |
| 15708571-m659 | 18:55:22, 46.6 s | CUTE-1.7+APD II, OdysseyFive | morse | 0.96 | 4.7 | `CUTE 87 CB AC 92 3C 30 2D 84 42 32 17` |
| 15714952-m3643 | 17:48:10, 9.0 s | CUBESAT XI-IV, PE0SAT-21 | morse | 0.80 | -2.9 | `UT201FF0D` |
| 15714952-m3068 | 17:47:12, 25.6 s | CUBESAT XI-IV, PE0SAT-21 | morse | 0.97 | 1.6 | `UT1WWW.SPACE.T.U-TOKYO.AC.JP` |
| 15714952-m2613 | 17:46:27, 13.3 s | CUBESAT XI-IV, PE0SAT-21 | morse | 0.98 | 4.4 | `UT6B7998A9935` |
| 15714952-m2226 | 17:45:48, 6.8 s | CUBESAT XI-IV, PE0SAT-21 | morse | 0.98 | 2.9 | `UT5FFFFFF` |
| 15714968-m1212 | 17:45:07, 9.1 s | CUBESAT XI-IV, PE0SAT-12 | morse | 0.97 | 1.6 | `UT43B4300` |
| 15714952-m1817 | 17:45:07, 9.1 s | CUBESAT XI-IV, PE0SAT-21 | morse | 0.98 | 4.4 | `UT43B4300` |
| 15714968-m793 | 17:44:25, 10.0 s | CUBESAT XI-IV, PE0SAT-12 | morse | 0.98 | 1.7 | `UT3E0AA003B` |
| 15714952-m1398 | 17:44:25, 10.0 s | CUBESAT XI-IV, PE0SAT-21 | morse | 0.99 | 5.7 | `UT3E0AA003B` |
| 15714968-m391 | 17:43:45, 8.3 s | CUBESAT XI-IV, PE0SAT-12 | morse | 0.96 | 0.3 | `UT201FDFF` |
| 15714952-m995 | 17:43:45, 8.4 s | CUBESAT XI-IV, PE0SAT-21 | morse | 0.88 | -3.2 | `UT201FDFF` |
| 15714968-m20 | 17:43:07, 5.2 s | CUBESAT XI-IV, PE0SAT-12 | morse | 0.95 | 24.1 | `TAC.JP` |
| 15714952-m542 | 17:43:00, 13.4 s | CUBESAT XI-IV, PE0SAT-21 | morse | 0.92 | -0.5 | `T EE -TN KEWG.AC.JP` |
| 15708222-p2814 | 17:41:43, 0.7 s | SONATE-2, EA1JAO - ORTEGAL CAP | packet |  | 7.5 | `(sent by people, not printed here)` |
| 15708222-p2652 | 17:41:27, 0.5 s | SONATE-2, EA1JAO - ORTEGAL CAP | packet |  | 9.4 | `(sent by people, not printed here)` |
| 15714691-d600 | 16:46:07, 0.0 s | LAPAN-A3, PE0SAT-11 | data |  |  | (1 binary frames) |
| 15703807-p2431-2 | 15:53:12, 1.2 s | LAPAN-A2, PAPUA OBSERVER | packet |  | 10.1 | `YB0X-1 via SGATE: telemetry #156: 144, 196, 253, 000, 000 bits 00000010` |
| 15703807-p2431 | 15:53:12, 1.2 s | LAPAN-A2, PAPUA OBSERVER | packet |  | 10.1 | `YB0X-1 via SGATE: status: 6C Bravo Satelit Indonesia` |
| 15713966-p360 | 15:49:24, 0.0 s | CUTE-1.7+APD II, Hamiltron | packet |  |  | `CUTE 88 CB AA 95 3C 30 2E 84 4D 33 17` |
| 15701964-v138 | 11:15:07, 6.9 s | ISS, STH_CBR_TRACKER | voice | 0.92 | 14.0 | `(sent by people, not printed here)` |

