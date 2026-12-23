"""Text-packet interpreter: SatNOGS demoddata frames -> source, destination, path, readable text.

Input is one demoddata file per frame, as SatNOGS stores it: usually the raw AX.25 frame
(address field + control + PID + info, no flags, no FCS), sometimes the same bytes written as
hex text, sometimes plain text (the CW decoder writes the letters it heard), sometimes a
non-AX.25 telemetry blob. Each is reported with a ``kind``:

* ``aprs``  - AX.25 UI frame whose information field is an APRS packet (position, Mic-E,
  message, status, telemetry, object, item, weather ...). ``aprs`` holds the parsed fields.
* ``ax25``  - a valid AX.25 frame that is not APRS. ``text`` holds the information field when
  it is readable, else it is empty and ``hex`` holds the bytes.
* ``raw``   - not AX.25. Readable text goes into ``text`` (e.g. CW decoder output), anything
  else into ``hex``.

Only the frame is interpreted. There are no callsign lookups and nothing is sent anywhere.

CLI: ``python -m comms.packets FRAME_FILE...`` (or ``--hex HEXSTRING``) prints
``{"frames":[{"src","dst","via","text","kind",...}]}``.
"""

from __future__ import annotations

import json
import re
import string
import sys
from pathlib import Path

__all__ = ["parse_frame", "parse_file", "parse_files", "parse_aprs", "decode_bytes"]

_CALL_CHARS = set(string.ascii_uppercase + string.digits + " ")
_PRINTABLE = set(range(0x20, 0x7F)) | {0x09, 0x0A, 0x0D}

# Mic-E standard message codes, indexed by the three message bits A, B, C (APRS 1.01, ch. 10).
_MICE_STD = {
    (1, 1, 1): "Off Duty", (1, 1, 0): "En Route", (1, 0, 1): "In Service", (1, 0, 0): "Returning",
    (0, 1, 1): "Committed", (0, 1, 0): "Special", (0, 0, 1): "Priority", (0, 0, 0): "Emergency",
}
_MICE_CUSTOM = {
    (1, 1, 1): "Custom-0", (1, 1, 0): "Custom-1", (1, 0, 1): "Custom-2", (1, 0, 0): "Custom-3",
    (0, 1, 1): "Custom-4", (0, 1, 0): "Custom-5", (0, 0, 1): "Custom-6",
}

_APRS_TYPES = set("!=/@`'\x1c\x1d:;>)T_$<}?{#*%[")


# ---------------------------------------------------------------- bytes -> AX.25

def _decode_address(b: bytes) -> tuple[str, int, bool, bool] | None:
    """One 7-byte AX.25 address -> (callsign, ssid, h_bit, last). None if not a valid address."""
    chars = []
    for x in b[:6]:
        if x & 1:
            return None
        c = chr(x >> 1)
        if c not in _CALL_CHARS:
            return None
        chars.append(c)
    call = "".join(chars)
    stripped = call.rstrip(" ")
    if not stripped or " " in stripped:
        return None
    s = b[6]
    return stripped, (s >> 1) & 0x0F, bool(s & 0x80), bool(s & 0x01)


def _fmt_call(call: str, ssid: int) -> str:
    return f"{call}-{ssid}" if ssid else call


def _readable(data: bytes) -> str | None:
    """Info field as text when it is (almost) all printable ASCII/UTF-8, else None."""
    if not data:
        return ""
    body = data.rstrip(b"\r\n\x00")
    if not body:
        return ""
    good = sum(1 for x in body if x in _PRINTABLE or x >= 0x80)
    if good / len(body) < 0.9:
        return None
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        if sum(1 for x in body if x >= 0x80) > len(body) * 0.1:
            return None
        text = body.decode("latin-1")
    return "".join(ch if ch.isprintable() or ch in "\t" else " " for ch in text).strip()


def _parse_ax25(data: bytes) -> dict | None:
    """Strict AX.25 parse. Returns None when the bytes are not a plausible AX.25 frame."""
    if len(data) < 15:
        return None
    addrs = []
    i = 0
    while True:
        if i + 7 > len(data) or len(addrs) >= 10:
            return None
        a = _decode_address(data[i:i + 7])
        if a is None:
            return None
        addrs.append(a)
        i += 7
        if a[3]:
            break
    if len(addrs) < 2 or i >= len(data):
        return None
    control = data[i]
    i += 1
    pid = None
    # I-frames (bit0 == 0) and UI frames (0x03, 0x13 with P/F) carry a PID byte.
    if (control & 0x01) == 0 or (control & 0xEF) == 0x03:
        if i >= len(data):
            return None
        pid = data[i]
        i += 1
    dst, src = addrs[0], addrs[1]
    via = [_fmt_call(c, s) + ("*" if h else "") for c, s, h, _ in addrs[2:]]
    return {
        "dst_call": dst[0], "dst_ssid": dst[1],
        "src": _fmt_call(src[0], src[1]), "dst": _fmt_call(dst[0], dst[1]),
        "via": via, "control": control, "pid": pid, "info": data[i:],
    }


_HEX_RE = re.compile(r"^(?:0x)?[0-9A-Fa-f]+$")


def _maybe_hex_text(data: bytes) -> bytes | None:
    """Bytes of a frame written as hex text ("82 A0 9E ..." or "82a09e..."), else None."""
    try:
        s = data.decode("ascii").strip()
    except UnicodeDecodeError:
        return None
    toks = s.replace(",", " ").split()
    if not toks or not all(_HEX_RE.match(t) for t in toks):
        return None
    toks = [t[2:] if t.lower().startswith("0x") else t for t in toks]
    if any(len(t) % 2 for t in toks):
        return None
    joined = "".join(toks)
    if len(joined) < 32 or not any(ch.isdigit() for ch in joined):
        return None
    return bytes.fromhex(joined)


def _strip_kiss(data: bytes) -> bytes:
    if len(data) > 2 and data[0] == 0xC0 and data[1] == 0x00:
        end = data.find(b"\xC0", 2)
        body = data[2:end if end > 0 else len(data)]
        return body.replace(b"\xDB\xDC", b"\xC0").replace(b"\xDB\xDD", b"\xDB")
    return data


# ---------------------------------------------------------------- APRS

def _lat_uncompressed(s: str) -> float | None:
    # DDMM.hhN, ambiguity spaces count as zero.
    if len(s) != 8 or s[7] not in "NSns":
        return None
    t = s[:7].replace(" ", "0")
    if not re.fullmatch(r"[0-9]{4}\.[0-9]{2}", t):  # str.isdigit() accepts Latin-1 superscripts
        return None
    v = int(t[:2]) + float(t[2:7]) / 60
    if v > 90:
        return None
    return round(-v if s[7] in "Ss" else v, 5)


def _lon_uncompressed(s: str) -> float | None:
    # DDDMM.hhE
    if len(s) != 9 or s[8] not in "EWew":
        return None
    t = s[:8].replace(" ", "0")
    if not re.fullmatch(r"[0-9]{5}\.[0-9]{2}", t):
        return None
    v = int(t[:3]) + float(t[3:8]) / 60
    if v > 180:
        return None
    return round(-v if s[8] in "Ww" else v, 5)


def _b91(s: str) -> int | None:
    n = 0
    for ch in s:
        o = ord(ch) - 33
        if not 0 <= o <= 90:
            return None
        n = n * 91 + o
    return n


def _altitude(comment: str) -> tuple[float | None, str]:
    m = re.search(r"/A=(-?\d{5,6})", comment)
    if not m:
        return None, comment
    feet = int(m.group(1))
    return round(feet * 0.3048, 1), (comment[:m.start()] + comment[m.end():]).strip()


def _position(body: str) -> dict | None:
    """Uncompressed or compressed position at the start of body."""
    if len(body) >= 19 and (body[0].isdigit() or body[0] == " "):
        lat = _lat_uncompressed(body[0:8])
        lon = _lon_uncompressed(body[9:18])
        if lat is None or lon is None:
            return None
        out = {"lat": lat, "lon": lon, "symbol": body[8] + body[18], "comment": body[19:]}
        m = re.match(r"(\d{3})/(\d{3})", out["comment"])
        if m and out["symbol"][1] != "_":
            out["course"] = int(m.group(1))
            out["speed_kmh"] = round(int(m.group(2)) * 1.852, 1)
            out["comment"] = out["comment"][7:]
        out["alt_m"], out["comment"] = _altitude(out["comment"])
        out["comment"] = out["comment"].strip()
        out["format"] = "uncompressed"
        return out
    if len(body) >= 13 and (body[0] in "/\\" or body[0].isupper() or "a" <= body[0] <= "j"):
        y, x = _b91(body[1:5]), _b91(body[5:9])
        if y is None or x is None:
            return None
        lat = 90 - y / 380926.0
        lon = -180 + x / 190463.0
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return None
        out = {"lat": round(lat, 5), "lon": round(lon, 5), "symbol": body[0] + body[9],
               "comment": body[13:], "format": "compressed"}
        out["alt_m"], out["comment"] = _altitude(out["comment"])
        out["comment"] = out["comment"].strip()
        return out
    return None


def _timestamp(s: str) -> str | None:
    if re.match(r"[0-9]{6}[zh/]", s):
        return s[:7]
    return None


def _mic_e(dst_call: str, info: str) -> dict | None:
    d = dst_call.ljust(6)
    if len(info) < 9:
        return None
    digits, bits, custom = [], [], False
    for k, ch in enumerate(d):
        if "0" <= ch <= "9":
            digits.append(int(ch)); bit = 0
        elif ch == "L":
            digits.append(0); bit = 0
        elif "P" <= ch <= "Y":
            digits.append(ord(ch) - ord("P")); bit = 1
        elif ch == "Z":
            digits.append(0); bit = 1
        elif "A" <= ch <= "K" and k < 3:
            digits.append(ord(ch) - ord("A") if ch != "K" else 0); bit = 1; custom = True
        else:
            return None
        if k < 3:
            bits.append(bit)
    lat = digits[0] * 10 + digits[1] + (digits[2] * 10 + digits[3] + (digits[4] * 10 + digits[5]) / 100) / 60
    north = "P" <= d[3] <= "Z"
    lon_offset = 100 if "P" <= d[4] <= "Z" else 0
    west = "P" <= d[5] <= "Z"
    lon_deg = ord(info[1]) - 28 + lon_offset
    if 180 <= lon_deg <= 189:
        lon_deg -= 80
    elif 190 <= lon_deg <= 199:
        lon_deg -= 190
    lon_min = ord(info[2]) - 28
    if lon_min >= 60:
        lon_min -= 60
    lon_hun = ord(info[3]) - 28
    lon = lon_deg + (lon_min + lon_hun / 100) / 60
    if not (0 <= lat <= 90 and 0 <= lon <= 180):
        return None
    sp, dc, se = ord(info[4]) - 28, ord(info[5]) - 28, ord(info[6]) - 28
    speed_kn = sp * 10 + dc // 10
    if speed_kn >= 800:
        speed_kn -= 800
    course = (dc % 10) * 100 + se
    if course >= 400:
        course -= 400
    key = tuple(bits)
    if custom and key != (0, 0, 0):
        message = _MICE_CUSTOM.get(key, "Custom")
    else:
        message = _MICE_STD[key]
    comment = info[9:]
    alt_m = None
    # The radio-type byte comes before the altitude: ]"4T}text
    if comment[:1] in ("]", ">", "`", "'"):
        comment = comment[1:]
    if len(comment) >= 4 and comment[3] == "}":
        a = _b91(comment[:3])
        if a is not None:
            alt_m = a - 10000
            comment = comment[4:]
    comment = comment.rstrip()
    if comment[-1:] in ("=", "^"):
        comment = comment[:-1]
    return {
        "type": "mic-e", "lat": round(lat if north else -lat, 5), "lon": round(-lon if west else lon, 5),
        "symbol": info[8] + info[7], "course": course, "speed_kmh": round(speed_kn * 1.852, 1),
        "alt_m": alt_m, "mic_e_message": message, "emergency": message == "Emergency",
        "comment": comment.strip(),
    }


def parse_aprs(info: str, dst_call: str = "") -> dict | None:
    """Parse an APRS information field. Returns None when the first byte is not an APRS type."""
    if not info:
        return None
    t = info[0]
    if t not in _APRS_TYPES:
        return None
    out: dict
    if t in "`'\x1c\x1d":
        out = _mic_e(dst_call, info) or {"type": "mic-e", "error": "undecodable", "comment": info[1:]}
    elif t in "!=":
        pos = _position(info[1:])
        out = {"type": "position", **pos} if pos else {"type": "position", "error": "undecodable", "comment": info[1:]}
        out["messaging"] = t == "="
    elif t in "/@":
        ts = _timestamp(info[1:])
        pos = _position(info[8:]) if ts else None
        out = {"type": "position", "timestamp": ts, **pos} if pos else \
            {"type": "position", "error": "undecodable", "comment": info[1:]}
        out["messaging"] = t == "@"
    elif t == ":":
        m = re.match(r":(.{9}):(.*)$", info, re.S)
        if not m:
            out = {"type": "message", "error": "undecodable", "comment": info[1:]}
        else:
            addressee, body = m.group(1).strip(), m.group(2)
            msgno = None
            mm = re.match(r"(.*)\{([A-Za-z0-9]{1,5})(?:\}[A-Za-z0-9]{0,5})?$", body, re.S)
            if mm:
                body, msgno = mm.group(1), mm.group(2)
            sub = "message"
            if re.match(r"(ack|rej)[A-Za-z0-9]{1,5}$", body):
                sub = body[:3]
            elif addressee.startswith("BLN"):
                sub = "bulletin"
            elif re.match(r"(PARM|UNIT|EQNS|BITS)\.", body):
                sub = "telemetry-definition"
            out = {"type": sub if sub != "message" else "message", "addressee": addressee,
                   "message": body.strip(), "msgno": msgno}
    elif t == ">":
        out = {"type": "status", "status": info[1:].strip()}
        ts = _timestamp(info[1:])
        if ts and ts.endswith("z"):
            out["timestamp"] = ts
            out["status"] = info[8:].strip()
    elif t == "T" and info.startswith("T#"):
        parts = info[2:].split(",")
        out = {"type": "telemetry", "seq": parts[0].strip(), "values": [p.strip() for p in parts[1:6]],
               "bits": parts[6].strip()[:8] if len(parts) > 6 else None}
    elif t in ";)":
        if t == ";" and len(info) >= 18:
            name, live, ts = info[1:10].strip(), info[10] == "*", _timestamp(info[11:])
            pos = _position(info[18:]) if ts else None
        else:
            m = re.match(r"\)([^!_]{3,9})([!_])", info)
            name = m.group(1) if m else info[1:10]
            live = bool(m and m.group(2) == "!")
            ts = None
            pos = _position(info[m.end():]) if m else None
        out = {"type": "object" if t == ";" else "item", "name": name.strip(), "alive": live}
        if ts:
            out["timestamp"] = ts
        out.update(pos or {"comment": info[1:]})
    elif t == "_":
        out = {"type": "weather", "report": info[1:].strip()}
    elif t == "}":
        out = {"type": "third-party", "inner": info[1:].strip()}
    else:
        names = {"$": "nmea", "<": "capabilities", "?": "query", "{": "user-defined", "#": "peet-weather",
                 "*": "peet-weather", "%": "agrelo", "[": "maidenhead", "T": "other", "\x1c": "mic-e",
                 "\x1d": "mic-e"}
        out = {"type": names.get(t, "other"), "content": info[1:].strip()}
    if out.get("type") in ("position", "object", "item", "status") and "emergency" not in out:
        txt = out.get("comment") or out.get("status") or ""
        # Convention: the word EMERGENCY in capitals. "Emergency net Sunday" is not one.
        out["emergency"] = bool(re.search(r"\bEMERGENCY\b(?!\s+(?:NET|EXERCISE|DRILL|TEST)\b)", txt))
    return out


def _fmt_latlon(lat: float, lon: float) -> str:
    return f"{abs(lat):.4f}{'N' if lat >= 0 else 'S'} {abs(lon):.4f}{'E' if lon >= 0 else 'W'}"


def _aprs_text(a: dict) -> str:
    """One readable line for an APRS packet."""
    t = a.get("type")
    bits = []
    if "lat" in a and "lon" in a:
        where = _fmt_latlon(a["lat"], a["lon"])
        label = {"mic-e": "Mic-E position", "object": f"object {a.get('name', '')}",
                 "item": f"item {a.get('name', '')}"}.get(t, "position")
        bits.append(f"{label} {where}")
        if a.get("alt_m") is not None:
            bits.append(f"alt {a['alt_m']:.0f} m")
        if a.get("speed_kmh"):
            bits.append(f"{a['speed_kmh']:.0f} km/h course {a.get('course', 0)}")
        if t == "mic-e":
            bits.append(f"message: {a['mic_e_message']}")
        if a.get("comment"):
            bits.append(a["comment"])
        return "; ".join(bits)
    if t in ("message", "bulletin", "ack", "rej", "telemetry-definition"):
        return f"{t} to {a.get('addressee', '')}: {a.get('message', '')}"
    if t == "status":
        return f"status: {a.get('status', '')}"
    if t == "telemetry":
        return f"telemetry #{a.get('seq')}: {', '.join(a.get('values') or [])}" + \
            (f" bits {a['bits']}" if a.get("bits") else "")
    if t == "weather":
        return f"weather: {a.get('report', '')}"
    if t == "third-party":
        return f"third-party: {a.get('inner', '')}"
    return a.get("comment") or a.get("content") or ""


# ---------------------------------------------------------------- frames

def decode_bytes(data: bytes) -> dict:
    """Interpret one demoddata frame. Always returns a dict with src, dst, via, text, kind."""
    data = _strip_kiss(data)
    hex_src = False
    ax = _parse_ax25(data)
    if ax is None:
        hb = _maybe_hex_text(data)
        if hb is not None:
            ax = _parse_ax25(_strip_kiss(hb))
            if ax is not None:
                data, hex_src = hb, True
            else:
                return {"src": "", "dst": "", "via": [], "text": "", "kind": "raw",
                        "hex": hb.hex(), "length": len(hb), "hex_text": True}
    if ax is None:
        txt = _readable(data)
        out = {"src": "", "dst": "", "via": [], "text": txt or "", "kind": "raw", "length": len(data)}
        if txt is None:
            out["hex"] = data.hex()
        return out
    info: bytes = ax["info"]
    out = {"src": ax["src"], "dst": ax["dst"], "via": ax["via"], "text": "", "kind": "ax25",
           "control": f"0x{ax['control']:02x}",
           "pid": None if ax["pid"] is None else f"0x{ax['pid']:02x}",
           "length": len(data)}
    if hex_src:
        out["hex_text"] = True
    is_ui = (ax["control"] & 0xEF) == 0x03
    if is_ui and ax["pid"] == 0xF0 and info:
        info_s = info.decode("latin-1").rstrip("\r\n\x00")
        # Mic-E packs binary position bytes into the info field; every other APRS type is text.
        mic_e = info[:1] in (b"`", b"'", b"\x1c", b"\x1d")
        aprs = parse_aprs(info_s, ax["dst_call"]) if mic_e or _readable(info) is not None else None
        if aprs is not None:
            out["kind"] = "aprs"
            out["aprs"] = aprs
            out["info"] = "".join(ch if ch.isprintable() else "." for ch in info_s)
            out["text"] = _aprs_text(aprs)
            out["emergency"] = bool(aprs.get("emergency"))
            return out
    txt = _readable(info)
    if txt is None:
        out["hex"] = info.hex()
    else:
        out["text"] = txt
    return out


def parse_frame(data: bytes | str) -> dict:
    """bytes, or a hex string, -> frame dict."""
    if isinstance(data, str):
        data = bytes.fromhex("".join(data.split()))
    return decode_bytes(data)


def parse_file(path: str | Path) -> dict:
    p = Path(path)
    fr = decode_bytes(p.read_bytes())
    fr["file"] = p.name
    return fr


def parse_files(paths) -> dict:
    """The CLI's dict for a list of frame files."""
    frames = []
    for p in paths:
        try:
            frames.append(parse_file(p))
        except OSError as e:
            frames.append({"src": "", "dst": "", "via": [], "text": "", "kind": "raw",
                           "file": str(p), "error": str(e)})
    return {"frames": frames}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    if argv[0] == "--hex":
        res = {"frames": [parse_frame(h) for h in argv[1:]]}
    else:
        res = parse_files(argv)
    json.dump(res, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
