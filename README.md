# Aoslos

> **Draft, 22 Dec 2026.** Research is still running; where this file and `research/` disagree, `research/` governs. The name comes from AOS/LOS, acquisition and loss of signal: the moments a satellite rises above and sets below a station's horizon. (Local folder and early notes still say "OpenSpace", the first working name.)

## The main idea

Thousands of volunteers already run radio ground stations, and hundreds of satellites transmit signals anyone may receive. Together they form a **grid**: an open communications and data constellation that nobody owns and anybody can join. Today that grid is hard to see and hard to use unless you are a radio amateur.

This project makes the grid visible and usable for everyone, for free: one globe in the browser that shows what is in orbit, who on the ground can hear it, what it is sending, and lets you look and listen yourself. Open source, community run, built on top of existing open networks and not as a replacement for them.

## Concepts

| Term | Meaning |
|---|---|
| **Ground node / station** | A volunteer's receiver (antenna + software-defined radio + small computer) that records satellite passes. |
| **SatNOGS** | The largest open network of such stations, run by the Libre Space Foundation. It has a station network (who heard what) and a database (which satellite transmits on which frequency, in which mode). Our main data source. |
| **Pass** | The few minutes a satellite is above a station's horizon. Outside a pass the station cannot hear it. |
| **Transmitter / mode** | One signal a satellite sends: FM voice, CW (Morse) beacon, BPSK/FSK/GMSK telemetry, LoRa, SSTV pictures, and so on. The mode tells us what kind of data we can show. |
| **Telemetry** | Health and sensor values a satellite broadcasts; decodable into named fields for many CubeSats. |
| **APT / LRPT / HRPT** | Weather-satellite image downlinks (low to high resolution) that a station can turn into pictures of the clouds below it. |
| **Repeater / digipeater** | A satellite that re-sends what people transmit to it (voice or short text packets, e.g. APRS via the ISS), so everyone under it can hear the message. |
| **Meshtastic** | An off-grid LoRa mesh radio network; a possible way to move small messages to and from a node where there is no internet. |
| **TinyGS** | A second open ground-station network, for LoRa satellites. |

## What we are building

1. **Globe + catalogue (first version).** 3D Earth with every SatNOGS station and every tracked satellite moving in real time. Click a satellite: its transmitters, modes and latest received data. Click a station: what it can hear now and next.
2. **Live listening.** Where a station owner agrees, hear VHF/UHF from that region in the browser. We start with stations and web receivers that are already publicly available.
3. **Weather overlay.** Images received by nodes (APT/LRPT/HRPT), placed on the ground where they were taken, with official open imagery filling the gaps.
4. **Messages through space.** Show what people send via satellites (voice repeaters, APRS and other packets) and flag distress signals responsibly.
5. **More modules.** Telemetry dashboards, "what can I hear from here now", network coverage gaps, interesting CubeSats with special sensors. Candidates are being researched.

## Why

- **Access.** Space technology is mostly closed and expensive. The signals overhead are not. A person with a browser should be able to use them.
- **Resilience.** A grid of independent volunteer stations and open satellites keeps working when central services do not.
- **Community.** Every new station improves coverage for everyone; a clear map of the gaps shows where the next one helps most.

## Status

- Research in progress: `research/01`–`07` (SatNOGS data, live nodes and Meshtastic, weather imagery, globe technology and prior art, uplink messages and law, special satellites, architecture). Claims there are tagged as verified, secondary or unconfirmed.
- No application code yet. Next: choose the name, then build the globe + catalogue.
- The original brief is in `1.md`.

## People

Adam (asdfgh0318) and Maksym (dontriskit).
