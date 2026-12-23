#!/usr/bin/env python3
"""Meshtastic bridge: Aoslos comms events <-> short mesh texts (docs/mesh.md).

  send    comms events (docs/comms-format.md) -> alert texts on the mesh
  encode  off-grid station side: one decoded result -> an "AOS1" text
  listen  gateway side: "AOS1" texts from allowed nodes -> comms events in data/mesh/inbox.json

Nothing is transmitted unless --send is given; without it everything is a dry run.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from comms import callsigns, distress  # noqa: E402

PAYLOAD_MAX = 233   # meshtastic mesh_pb2.Constants.DATA_PAYLOAD_LEN, bytes
DEFAULT_LIMIT = 200  # headroom (direct messages with public-key encryption need 12 more bytes)
MIN_LIMIT = 180     # the fixed wording of the call-for-help alert must fit
PROTO = "AOS1"
KINDS = {"v": "voice", "m": "morse", "p": "packet", "d": "data", "c": "carrier"}
CODES = {v: k for k, v in KINDS.items()}
LABEL = {"voice": "voice", "morse": "Morse", "packet": "packet", "data": "data burst", "carrier": "carrier"}
BEACON_406 = (406_000_000, 406_100_000)  # Cospas-Sarsat: never relayed, in either direction


class Skip(ValueError):
    """The event or message must not be relayed; the text says why."""


# ---------- text helpers ----------

_POSITIONS = [
    re.compile(r"\d{4}\.[\d ]{2}[NS].\d{5}\.[\d ]{2}[EW]"),        # APRS uncompressed
    re.compile(r"(?<![^\s>:])[!=][/\\][!-{]{8}.{3}"),               # APRS compressed
    re.compile(r"-?\d{1,2}\.\d{3,}\s*[,; ]\s*-?\d{1,3}\.\d{3,}"),   # decimal degrees
]


def clean(text: str) -> str:
    """One line, no control characters."""
    return " ".join("".join(c if c.isprintable() else " " for c in str(text or "")).split())


def strip_positions(text: str) -> str:
    for rx in _POSITIONS:
        text = rx.sub("[position]", text)
    return text


def nbytes(s: str) -> int:
    return len(s.encode("utf-8"))


def cut(text: str, limit: int) -> str:
    """At most `limit` UTF-8 bytes, never splitting a character; "…" marks a cut."""
    if nbytes(text) <= limit:
        return text
    if limit < 3:
        return ""
    return text.encode("utf-8")[: limit - 3].decode("utf-8", "ignore").rstrip() + "…"


def parse_time(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_406(freq) -> bool:
    return bool(freq) and BEACON_406[0] <= freq <= BEACON_406[1]


def is_help(event: dict) -> bool:
    return bool(event.get("help")) or distress.scan(event.get("text") or "", event.get("kind") or "voice")["flag"]


# ---------- event -> mesh ----------

def format_alert(event: dict, limit: int = DEFAULT_LIMIT) -> str:
    """One comms event as one text of at most `limit` bytes.

    A possible call for help never quotes what was heard: a distress phrase is not put on the air.
    """
    if not MIN_LIMIT <= limit <= PAYLOAD_MAX:
        raise ValueError(f"limit must be {MIN_LIMIT}..{PAYLOAD_MAX} bytes")
    kind = event.get("kind")
    if kind not in CODES:
        raise Skip(f"unknown kind {kind!r}")
    if is_406(event.get("freq")):
        raise Skip("406 MHz distress-beacon band is never relayed")
    sat = cut(clean(event.get("sat_name") or f"NORAD {event.get('norad', '?')}"), 24)
    station = cut(clean(event.get("station_name") or f"station {event.get('station', '?')}"), 20)
    when = datetime.fromtimestamp(parse_time(event["time"]), timezone.utc).strftime("%m-%d %H:%MZ")
    where = f"{sat} via {station} {when}"
    if event.get("freq"):
        where += f" {event['freq'] / 1e6:.3f}"
    if is_help(event):
        obs = re.search(r"/observations/(\d+)/", event.get("source") or "")
        tail = f" obs {obs.group(1)}" if obs else ""
        return cut(f"Aoslos: POSSIBLE call for help, machine detected, may be wrong. {where}{tail}. "
                   "Listen before acting; not an emergency service.", limit)
    head = f"Aoslos {LABEL[kind]} {where}"
    text = strip_positions(clean(event.get("text")))
    if not text or kind in ("data", "carrier"):
        return cut(head, limit)
    conf = event.get("conf")
    tail = f" (auto {round(conf * 100)}%)" if kind in ("voice", "morse") and isinstance(conf, (int, float)) else ""
    head += ": "
    return head + cut(text, limit - nbytes(head) - nbytes(tail)) + tail


# ---------- off-grid station <-> gateway ----------

HELP_MARK = "[help?] words not repeated, listen to the recording"


def encode_result(kind: str, norad: int, t: float, freq: int = 0, conf: float | None = None,
                  text: str = "", limit: int = DEFAULT_LIMIT) -> str:
    """AOS1;kind;norad;unix_time;freq_kHz;conf_percent;text  (text last, may contain ';')."""
    if not MIN_LIMIT <= limit <= PAYLOAD_MAX:
        raise ValueError(f"limit must be {MIN_LIMIT}..{PAYLOAD_MAX} bytes")
    if is_406(freq):
        raise Skip("406 MHz distress-beacon band is never relayed")
    c = "" if conf is None else str(round(min(max(conf, 0), 1) * 100))
    head = f"{PROTO};{CODES[kind]};{int(norad)};{int(t)};{round(freq / 1000) if freq else ''};{c};"
    # the caller gates calls for help (--allow-help); even then the words heard never go back on the air
    body = HELP_MARK if distress.scan(text, kind)["flag"] else strip_positions(clean(text))
    return head + cut(body, limit - nbytes(head))


def decode_result(message: str, node: str, station_map: dict, sats: dict, stations: dict,
                  now: float | None = None) -> dict:
    """A received AOS1 text -> a comms event. Raises Skip for anything not trusted or malformed.

    The station comes from our allow-list (mesh node id -> SatNOGS station id), never from the text.
    """
    now = time.time() if now is None else now
    if node not in station_map:
        raise Skip(f"node {node} is not in the station map")
    if nbytes(message) > PAYLOAD_MAX:
        raise Skip("longer than a mesh payload")
    parts = message.split(";", 6)
    if len(parts) != 7 or parts[0] != PROTO or parts[1] not in KINDS:
        raise Skip("not an AOS1 result")
    try:
        norad, t = int(parts[2]), int(parts[3])
        freq = int(parts[4]) * 1000 if parts[4] else 0
        conf = int(parts[5]) / 100 if parts[5] else None
    except ValueError:
        raise Skip("bad number") from None
    if not (0 < norad < 1_000_000_000 and 0 <= freq < 10**12 and (conf is None or 0 <= conf <= 1)):
        raise Skip("number out of range")
    if not now - 48 * 3600 <= t <= now + 600:
        raise Skip("time is more than 48 h old or in the future")
    if is_406(freq):
        raise Skip("406 MHz distress-beacon band is never relayed")
    kind = KINDS[parts[1]]
    text = "" if kind in ("data", "carrier") else strip_positions(clean(parts[6]))
    scan = {"flag": True, "terms": ["reported by the station"]} if text.startswith("[help?]") else distress.scan(text, kind)
    station = station_map[node]
    sat = sats.get(norad, {})
    return {
        "id": f"mesh-{node.lstrip('!')}-{t}-{norad}-{parts[1]}", "time": iso(t), "duration_s": 0,
        "kind": kind, "sat": sat.get("id", ""), "norad": norad, "sat_name": sat.get("name", f"NORAD {norad}"),
        "station": station, "station_name": stations.get(station, {}).get("name", f"station {station}"),
        "freq": freq, "mode": "", "text": text, "lang": "", "conf": conf,
        "callsigns": callsigns.extract(text), "help": scan["flag"], "help_terms": scan["terms"],
        "snr_db": None, "live": False, "source": "", "via": "meshtastic", "mesh_node": node,
    }


def load_snapshot(path: Path = ROOT / "web/data/snapshot.json"):
    try:
        snap = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return {}, {}
    return ({s["norad"]: s for s in snap["satellites"] if s.get("norad")},
            {s["id"]: s for s in snap["stations"]})


def write_json(path: Path, doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def add_to_inbox(path: Path, event: dict) -> bool:
    """Newest first, at most 200. False if the id is already there (mesh retransmissions)."""
    try:
        events = json.loads(path.read_text(encoding="utf-8"))["events"] if path.exists() else []
    except (ValueError, KeyError, TypeError):
        path.replace(path.with_suffix(".bad"))      # keep the damaged file for a person, start a new one
        events = []
    if any(e["id"] == event["id"] for e in events):
        return False
    events = sorted([event, *events], key=lambda e: e["time"], reverse=True)[:200]
    write_json(path, {"generated": iso(time.time()), "events": events})
    return True


# ---------- radio ----------

class DryRunTransport:
    """Records instead of transmitting."""
    live = False

    def __init__(self, out=None):
        self.sent: list[tuple[str, int | None]] = []
        self.out = out

    def send_text(self, text: str, channel: int | None = None) -> None:
        self.sent.append((text, channel))
        print(f"[dry run, {nbytes(text)} bytes] {text}", file=self.out or sys.stdout)

    def close(self) -> None:
        pass


class MeshtasticTransport:
    """A radio on USB (serial) or reachable over TCP, through the meshtastic Python API."""
    live = True

    def __init__(self, serial: str | None = None, host: str | None = None, interface=None):
        if interface is None:  # imported here so dry runs need no extra package
            if host:
                from meshtastic.tcp_interface import TCPInterface
                interface = TCPInterface(hostname=host)
            else:
                from meshtastic.serial_interface import SerialInterface
                interface = SerialInterface(devPath=serial)
        self.iface = interface

    def send_text(self, text: str, channel: int | None = None) -> None:
        if channel is None:
            raise ValueError("a channel index is required to transmit")
        if nbytes(text) > PAYLOAD_MAX:
            raise ValueError("text does not fit one mesh packet")
        self.iface.sendText(text, channelIndex=channel)

    def subscribe(self, callback) -> None:
        """callback(node_id, text, channel_index) for every received text message."""
        from pubsub import pub

        def on_text(packet, interface):  # names fixed by the meshtastic topic
            if interface is not self.iface:
                return
            text = packet.get("decoded", {}).get("text")
            if text and packet.get("fromId"):
                callback(packet["fromId"], text, packet.get("channel", 0))

        self._listener = on_text  # pubsub holds only a weak reference
        pub.subscribe(on_text, "meshtastic.receive.text")

    def close(self) -> None:
        self.iface.close()


# ---------- send with policy ----------

def send_events(events, transport, *, state: dict, channel=None, limit=DEFAULT_LIMIT, allow_help=False,
                max_age_min=60.0, min_interval=60.0, max_messages=5, sample=False,
                now=None, sleep=time.sleep, log=lambda m: print(m, file=sys.stderr)) -> list[str]:
    """Format and send. On a live radio: no test data, no repeats, nothing stale,
    calls for help only with allow_help, and `min_interval` seconds between packets (airtime)."""
    if transport.live and sample:
        raise Skip("this is test data (sample: true); it is never put on the air")
    clock = now if now is not None else time.time
    sent = []
    done = state.setdefault("sent", [])
    events = [e for e in events if isinstance(e, dict)]
    # at most max_messages per run: possible calls for help first, then what has text, then bare notices; oldest first
    rank = lambda e: 0 if e.get("help") is True else 1 if e.get("text") else 2
    for ev in sorted(events, key=lambda e: (rank(e), str(e.get("time") or ""))):
        if len(sent) >= max_messages:
            log(f"stopping after {max_messages} messages")
            break
        try:
            if transport.live:
                if ev.get("id") in done:
                    raise Skip("already sent")
                if clock() - parse_time(ev["time"]) > max_age_min * 60:
                    raise Skip(f"older than {max_age_min:g} min")
                if parse_time(ev["time"]) > clock() + 600:
                    raise Skip("dated in the future")
                if is_help(ev) and not allow_help:
                    raise Skip("possible call for help: needs --allow-help (a person decides)")
            text = format_alert(ev, limit)
        except (Skip, KeyError, TypeError, ValueError, AttributeError, OverflowError) as e:
            log(f"skip {ev.get('id')}: {e}")
            continue
        if transport.live:
            wait = state.get("last", 0) + min_interval - clock()
            if wait > 0:
                sleep(wait)
        transport.send_text(text, channel)
        sent.append(text)
        if transport.live:
            state["last"] = clock()
            done.append(ev.get("id"))
            del done[:-500]
    return sent


# ---------- CLI ----------

def station_map(pairs) -> dict:
    out = {}
    for p in pairs or []:
        node, _, sid = p.partition("=")
        if not re.fullmatch(r"![0-9a-f]{8}", node) or not sid.isdigit():
            raise SystemExit(f"--station-map expects !1a2b3c4d=STATION_ID, got {p!r}")
        out[node] = int(sid)
    return out


def main(argv=None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--serial", help="serial device of the radio (default: autodetect)")
    common.add_argument("--host", help="radio or meshtasticd reachable over TCP")
    common.add_argument("--channel", type=int, help="channel index; required with --send")
    common.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("send", parents=[common])
    s.add_argument("events", type=Path, help="comms.json (or one event object)")
    s.add_argument("--id", action="append", help="only these event ids")
    s.add_argument("--send", action="store_true", help="really transmit (default: dry run)")
    s.add_argument("--allow-help", action="store_true")
    s.add_argument("--max-age-min", type=float, default=60)
    s.add_argument("--min-interval", type=float, default=60)
    s.add_argument("--max-messages", type=int, default=5)
    s.add_argument("--state", type=Path, default=ROOT / "data/mesh/sent.json")

    e = sub.add_parser("encode", parents=[common])
    e.add_argument("--kind", required=True, choices=list(CODES))
    e.add_argument("--norad", required=True, type=int)
    e.add_argument("--freq", type=int, default=0, help="Hz")
    e.add_argument("--time", help="ISO 8601, default now")
    e.add_argument("--conf", type=float)
    e.add_argument("--text", default="")
    e.add_argument("--send", action="store_true", help="really transmit (default: dry run)")
    e.add_argument("--allow-help", action="store_true")

    li = sub.add_parser("listen", parents=[common])
    li.add_argument("--station-map", action="append", metavar="!NODE=STATION")
    li.add_argument("--inbox", type=Path, default=ROOT / "data/mesh/inbox.json")
    li.add_argument("--stdin", action="store_true", help="dry run: lines '!nodeid text' instead of a radio")

    a = ap.parse_args(argv)
    if getattr(a, "send", False) and a.channel is None:
        ap.error("--send needs --channel (use a private channel, not the public default)")
    radio = lambda: MeshtasticTransport(a.serial, a.host)  # noqa: E731

    if a.cmd == "send":
        doc = json.loads(a.events.read_text(encoding="utf-8"))
        events = doc.get("events", [doc])
        if a.id:
            events = [x for x in events if x.get("id") in a.id]
        sample = bool(doc.get("sample"))
        if a.send and sample:
            print("refused: this is test data (sample: true); it is never put on the air", file=sys.stderr)
            return 2
        state = json.loads(a.state.read_text()) if a.send and a.state.exists() else {}
        transport = radio() if a.send else DryRunTransport()
        try:
            send_events(events, transport, state=state, channel=a.channel, limit=a.limit,
                        allow_help=a.allow_help, max_age_min=a.max_age_min,
                        min_interval=a.min_interval, max_messages=a.max_messages, sample=sample)
        finally:
            if a.send:
                write_json(a.state, state)
            transport.close()
        return 0

    if a.cmd == "encode":
        t = parse_time(a.time) if a.time else time.time()
        try:
            msg = encode_result(a.kind, a.norad, t, a.freq, a.conf, a.text, a.limit)
        except Skip as ex:
            print(f"refused: {ex}", file=sys.stderr)
            return 2
        if a.send and distress.scan(a.text, a.kind)["flag"] and not a.allow_help:
            print("refused: possible call for help in the text; a person must pass --allow-help", file=sys.stderr)
            return 2
        transport = radio() if a.send else DryRunTransport()
        try:
            transport.send_text(msg, a.channel)
            if a.send:
                time.sleep(2)  # let the radio take the packet before the port closes
        finally:
            transport.close()
        return 0

    nodes = station_map(a.station_map)
    if not nodes:
        ap.error("listen needs at least one --station-map (messages from unknown nodes are dropped)")
    sats, stations = load_snapshot()

    def handle(node, text, channel=0):
        if a.channel is not None and channel != a.channel:
            return
        if not text.startswith(PROTO + ";"):
            return
        try:
            event = decode_result(text, node, nodes, sats, stations)
        except Skip as ex:
            print(f"drop from {node}: {ex}", file=sys.stderr)
            return
        if add_to_inbox(a.inbox, event):
            print(json.dumps(event, ensure_ascii=False), flush=True)

    if a.stdin:
        for line in sys.stdin:
            node, _, text = line.rstrip("\n").partition(" ")
            handle(node, text)
        return 0
    transport = radio()
    transport.subscribe(handle)
    print("listening; Ctrl-C to stop", file=sys.stderr)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        return 0
    finally:
        transport.close()


if __name__ == "__main__":
    sys.exit(main())
