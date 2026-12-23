#!/usr/bin/env python3
"""Write web/data/interpreters.json: the mode table, the refinement rules and the counts.

    python3 tests/interpreters/build.py

This file is the source of the table; do not edit the JSON by hand. The page module applies the same
rules in JavaScript (web/modules/interpreters.js); test_interpreters.py checks that both agree.
"""
import collections
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "web" / "data" / "snapshot.json"
OUT = ROOT / "web" / "data" / "interpreters.json"
NONE_MODE = "(not given)"

KINDS = {  # kind -> label, interpreter that would read it, highlight colour
    "voice": {"label": "Voice", "interpreter": "speech", "color": "#f472b6"},
    "morse": {"label": "Morse code", "interpreter": "morse", "color": "#fde047"},
    "packet text": {"label": "Text messages (packets)", "interpreter": "packets", "color": "#a3e635"},
    "telemetry": {"label": "Telemetry (health and sensor values)", "interpreter": "telemetry", "color": "#fb923c"},
    "image": {"label": "Pictures", "interpreter": "images", "color": "#818cf8"},
    "navigation": {"label": "Navigation and tracking", "interpreter": "nav", "color": "#2dd4bf"},
    "unknown": {"label": "Unknown", "interpreter": "none", "color": "#f87171"},
}

# mode: (typical kind, frames, explanation, extra)
# frames = ground stations can turn this mode into data frames that packets/telemetry can read (assumption).
T, P, I, U = "telemetry", "packet text", "image", "unknown"
M = {
    "FM": ("voice", False, "Ordinary FM radio, as in walkie-talkies; the catalogue also uses it as a catch-all, so only entries that say voice or repeater count as voice.", {"default_kind": U}),
    "FMN": ("voice", False, "Narrow FM radio, a slimmer walkie-talkie signal; counted as voice only when the entry says so.", {"default_kind": U}),
    "USB": ("voice", False, "Single sideband (upper): speech or Morse relayed by a satellite that repeats a whole slice of band.", {"default_kind": U}),
    "AM": (U, False, "Amplitude modulation, the old broadcast style; the only entries here belong to a spacecraft docking system.", {}),
    "CW": ("morse", False, "Morse code: a tone switched on and off in short and long beeps.", {}),
    "AFSK": (P, True, "Data sent as two audible tones over FM, like an old telephone modem; used for APRS text messages.", {}),
    "AFSK TUBiX10": (T, True, "A two-tone audio data signal in the format of the TUBiX10 satellites of TU Berlin.", {}),
    "FSK": (T, True, "Data sent by hopping between two frequencies.", {}),
    "FSK AX.25 G3RUH": (T, True, "Two-frequency data at higher speed, packed the way amateur packet radio does it.", {}),
    "FSK AX.100 Mode 5": (T, True, "Two-frequency data in the format of the GomSpace AX100 satellite radio.", {}),
    "FSK QUBIK": (T, True, "Two-frequency data in the format of the QUBIK satellites.", {}),
    "GFSK": (T, True, "Two-frequency data with smoothed jumps so it takes less room on the air.", {}),
    "GFSK Pkst": (T, False, "A smoothed two-frequency data format used by a single satellite.", {}),
    "GMSK": (T, True, "A compact form of two-frequency data, common on small satellites.", {}),
    "GMSK USP": (T, True, "Compact data in the Unified SPUTNIX Protocol, used by many Russian CubeSats.", {}),
    "MSK": (T, True, "The tightest form of two-frequency data.", {}),
    "MSK AX.100 Mode 5": (T, True, "Tight two-frequency data in the GomSpace AX100 format.", {}),
    "FFSK": (T, False, "Fast two-tone data signal.", {}),
    "4FSK": (T, False, "Data sent by hopping between four frequencies.", {}),
    "GENESIS FSK": (T, False, "Two-frequency data in the format of the GENESIS satellite.", {}),
    "BPSK": (T, True, "Data sent by flipping the phase of the radio wave; robust with weak signals.", {}),
    "BPSK PMT-A3": (T, False, "Slow phase-flipping data from data-relay and tracking payloads.", {}),
    "DBPSK": (T, False, "Phase-flipping data where each bit is the change from the one before.", {}),
    "DUV": (T, True, "Data Under Voice: slow telemetry hidden below the sound of an FM repeater.", {}),
    "PSK": (T, False, "Data carried in shifts of the wave's phase.", {}),
    "DQPSK": (T, False, "Four-step phase data, read from the changes between steps.", {}),
    "DPSK": (U, False, "Phase-shift data; here used by a commercial messaging satellite.", {}),
    "QPSK": (U, False, "Four-step phase data, usually a fast stream whose content the catalogue does not say.", {}),
    "OQPSK": (U, False, "A variant of four-step phase data used for fast downlinks.", {}),
    "SQPSK": (I, False, "Staggered four-step phase data; here the direct broadcast of Earth-imaging instruments.", {}),
    "64-QAM": (U, False, "Very fast data varying both strength and phase of the wave.", {}),
    "OFDM": (P, False, "Many narrow signals side by side; here an amateur radio e-mail (Winlink) server.", {}),
    "DVB-S2": (U, False, "The satellite TV standard, reused for very fast data downlinks.", {}),
    "DSB": (T, False, "Direct Sounder Broadcast: atmosphere measurements from weather satellites.", {}),
    "LoRa": (T, False, "Long-range, low-power chirps, as used by sensor gadgets on the ground.", {}),
    "DOKA": (T, False, "Data signal of the DOKA radio family used on some Russian CubeSats.", {}),
    "SSTV": (I, False, "Slow-scan television: a still picture sent as sound over a minute or two.", {}),
    "SSDV": (I, False, "A still picture cut into small digital packets.", {}),
    "DATV": (I, False, "Digital amateur television: moving pictures.", {}),
    "LRPT": (I, False, "Low-resolution weather pictures of the Earth, as sent by the Meteor-M satellites.", {}),
    "HRPT": (I, False, "High-resolution weather pictures; needs a dish antenna.", {}),
    "AHRPT": (I, False, "Advanced high-resolution weather pictures; needs a dish antenna.", {}),
    "PSK31": (P, False, "Very slow, very narrow keyboard-to-keyboard text chat.", {}),
    "QPSK31": (P, False, "A four-step variant of the slow PSK31 text mode.", {}),
    "FT8": (P, False, "Very weak-signal mode exchanging tiny messages in 15-second slots.", {}),
    "WSJT": (P, False, "A family of weak-signal modes for tiny messages.", {}),
    "CERTO": (U, False, "Steady beacon used to measure the upper atmosphere; it carries no message.", {}),
    "SIDLOC": ("navigation", False, "A beacon that identifies a spacecraft and helps work out where it is.", {}),
    "UNKNOWN": (U, False, "The catalogue does not know how this signal is modulated.", {}),
    NONE_MODE: (U, False, "The catalogue entry gives no mode at all.", {}),
}

FMS = ["FM", "FMN"]
NOT_CW = [m for m in M if m not in ("CW",)]
# First match wins. "match" is a case-insensitive regex on the transmitter description
# (kept to syntax that Python and JavaScript read the same way).
RULES = [
    {"match": r"sarsat|meosar|cospas|to lut", "kind": U, "excluded": True,
     "note": "Relay of distress beacons: left alone on purpose."},
    {"match": r"^(cw )?carrier( wave)?$", "kind": U, "note": "A bare carrier: nothing to read."},
    {"modes": FMS, "match": r"sstv|imagery|hrit|\bgrb\b|secam", "kind": I},
    {"modes": NOT_CW, "match": r"aprs|digipeat|\bbbs\b", "kind": P},
    {"modes": FMS, "match": r"\bcw\b", "kind": "morse"},
    {"modes": NOT_CW, "match": r"gnss|\bgps\b", "kind": "navigation"},
    {"modes": NOT_CW, "match": r"sstv|ssdv|imagery|\bimage|camera|hamtv|\bdatv\b|\bhrit\b|\blrit\b|modis", "kind": I},
    {"modes": NOT_CW, "match": r"telem|tlm|tt&c|\bttc", "kind": T},
    {"modes": FMS, "match": r"voice|repeater|\bcrew\b|space ?suit|\bsuit \d|soyuz communication|orlan|\bssb\b|fm trans(ponder|ceiver)|[vu]/[vu] fm",
     "kind": "voice"},
    {"modes": ["USB"], "match": r"transponder|\blin\b|linear|\bssb\b|voice", "kind": "voice"},
]

VOICE_MODES = ["FM", "FMN", "USB"]
MORSE_MODES = ["CW", "FM", "FMN"]
IMAGE_SSTV_MODES = ["SSTV", "FM", "FMN"]
AMATEUR_BANDS_HZ = [[28e6, 29.7e6], [50e6, 54e6], [144e6, 148e6], [430e6, 440e6]]


def mode_entry(name):
    kind, frames, explain, extra = M.get(name, (U, False, "A mode Aoslos has no description for yet.", {}))
    interp = KINDS[kind]["interpreter"]
    built = (kind == "voice" and name in VOICE_MODES) or kind == "morse" \
        or (kind in (P, T) and frames) or (kind == I and name in ("SSTV", "LRPT"))
    if kind in (P, T) and not frames and kind == P:
        interp = "none"  # these text modes need their own demodulator; the packet parser cannot help
    return {"kind": kind, "interpreter": interp, "status": "built" if built else "none yet",
            "explain": explain, "frames": frames, **extra}


def classify(table, sat, tx):
    """Kind of data, interpreter and status of one transmitter of one satellite."""
    name = tx["mode"] or NONE_MODE
    mode = table["modes"].get(name) or mode_entry(name)
    rule = None
    for r in table["rules"]:
        if "modes" in r and name not in r["modes"]:
            continue
        if "match" in r and not re.search(r["match"], tx["d"] or "", re.I):
            continue
        rule = r
        break
    kind = rule["kind"] if rule else mode.get("default_kind", mode["kind"])
    interp = table["kinds"][kind]["interpreter"]
    built, note = False, (rule or {}).get("note", "")
    if kind == "voice":
        in_band = any(a <= (tx["dl"] or 0) <= b for a, b in table["amateur_bands_hz"])
        built = name in table["voice_modes"] and in_band
        if not in_band:
            note = "Outside the amateur bands, so not transcribed."
    elif kind == "morse":
        built = name in table["morse_modes"] and (tx["dl"] or 0) < 1e9
        if not built:
            note = "Above 1 GHz: usually a bare beacon carrier, and few volunteer stations can receive it."
    elif kind == P:
        built = mode["frames"] or name in ("FM", "FMN")
        if not built:
            interp = "none"
            note = "Needs its own demodulator."
    elif kind == T:
        built = bool(mode["frames"] and sat["decoder"])
        if not mode["frames"]:
            note = "This radio mode is not turned into data frames yet."
        elif not sat["decoder"]:
            note = "No decoder for this satellite in SatNOGS DB."
    elif kind == I:
        sstv = name == "SSTV" or (name in table["sstv_modes"] and bool(re.search("sstv", tx["d"] or "", re.I)))
        if sstv and re.search(r"robot[ -]?72", tx["d"] or "", re.I):
            sstv, note = False, "This SSTV format is not read yet."
        built = sstv or (name == "LRPT" and bool(re.search("meteor", sat["name"], re.I)))
    elif kind == "navigation":
        note = "The navigation layers use ground feeds, not this signal."
    elif not note:
        note = "What it carries is not known."
    return {"kind": kind, "interpreter": interp, "status": "built" if built else "none yet", "note": note}


def build():
    snap = json.loads(SNAPSHOT.read_text())
    active = [(s, t) for s in snap["satellites"] for t in s["tx"] if t["active"]]
    names = {t["mode"] or NONE_MODE for _, t in active}
    missing = names - set(M)
    if missing:
        print("WARNING: modes without a written explanation:", sorted(missing))
    table = {
        "snapshot": snap["generated"], "kinds": KINDS,
        "modes": {n: mode_entry(n) for n in names},
        "rules": RULES, "voice_modes": VOICE_MODES, "morse_modes": MORSE_MODES,
        "sstv_modes": IMAGE_SSTV_MODES, "amateur_bands_hz": AMATEUR_BANDS_HZ,
    }
    count = collections.defaultdict(lambda: {"sats": set(), "tx": 0, "covered": 0, "by_kind": collections.Counter()})
    total_kind = collections.Counter()
    for s, t in active:
        c = classify(table, s, t)
        row = count[t["mode"] or NONE_MODE]
        row["sats"].add(s["id"])
        row["tx"] += 1
        row["covered"] += c["status"] == "built"
        row["by_kind"][c["kind"]] += 1
        total_kind[c["kind"]] += 1
    for n, e in table["modes"].items():
        r = count[n]
        e["status"] = "built" if r["covered"] else "none yet"  # agrees with the counts shown next to it
        e["count"] = {"satellites": len(r["sats"]), "transmitters": r["tx"], "covered": r["covered"], "by_kind": dict(r["by_kind"])}
    table["modes"] = dict(sorted(table["modes"].items(), key=lambda kv: (-kv[1]["count"]["covered"], -kv[1]["count"]["transmitters"], kv[0])))
    table["totals"] = {"modes": len(names), "transmitters": len(active), "satellites": len({s["id"] for s, _ in active}),
                       "covered": sum(e["count"]["covered"] for e in table["modes"].values()), "by_kind": dict(total_kind)}
    return table


if __name__ == "__main__":
    t = build()
    OUT.write_text(json.dumps(t, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps(t["totals"]))
