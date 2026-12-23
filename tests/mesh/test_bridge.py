import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "ingest"), str(ROOT)]
import mesh  # noqa: E402
import mesh_bridge as mb  # noqa: E402

SAMPLE = json.loads((ROOT / "tests/comms-page/fixture.json").read_text())["events"]
NOW = mb.parse_time("2026-12-23T12:00:00Z")
EV = {"id": "1-0", "time": "2026-12-23T11:59:00Z", "kind": "voice", "sat_name": "SAUDISAT 1C", "norad": 27607,
      "station_name": "M0SZT", "freq": 436795000, "text": "hello", "conf": 0.62, "help": False}


def ev(**kw):
    return {**EV, **kw}


@pytest.mark.parametrize("limit", [mb.MIN_LIMIT, 200, mb.PAYLOAD_MAX])
@pytest.mark.parametrize("text", ["", "x" * 1000, "zażółć gęślą jaźń " * 40, "ж" * 500, "衛" * 300, "📡" * 100])
def test_size_limit_in_bytes(limit, text):
    for kind in mb.CODES:
        for help_ in (False, True):
            out = mb.format_alert(ev(kind=kind, text=text, help=help_, sat_name="S" * 90,
                                     station_name="Ł" * 90, source="https://network.satnogs.org/observations/999999999/"), limit)
            assert len(out.encode()) <= limit
        msg = mb.encode_result(kind, 999999999, NOW, 2_400_000_000, 1.0, text, limit)
        assert len(msg.encode()) <= limit


def test_every_sample_event_formats():
    for e in SAMPLE:
        assert len(mb.format_alert(e).encode()) <= mb.DEFAULT_LIMIT


def test_format_content():
    out = mb.format_alert(ev(text="line one\nline\ttwo\x00"))
    assert out == "Aoslos voice SAUDISAT 1C via M0SZT 12-23 11:59Z 436.795: line one line two (auto 62%)"
    assert mb.format_alert(ev(kind="carrier", text="")).startswith("Aoslos carrier SAUDISAT 1C")


def test_long_text_is_marked_and_keeps_confidence():
    out = mb.format_alert(ev(text="word " * 200))
    assert "… (auto 62%)" in out


def test_limit_range():
    for bad in (50, mb.PAYLOAD_MAX + 1):
        with pytest.raises(ValueError):
            mb.format_alert(EV, bad)


def test_payload_constant_matches_library():
    mesh_pb2 = pytest.importorskip("meshtastic.protobuf.mesh_pb2")
    assert mesh_pb2.Constants.DATA_PAYLOAD_LEN == mb.PAYLOAD_MAX


def test_help_never_quotes_heard_text():
    for e in [x for x in SAMPLE if x["help"]] + [ev(text="mayday mayday mayday", help=False)]:
        out = mb.format_alert(e)
        assert "POSSIBLE call for help" in out and "may be wrong" in out and "not an emergency service" in out
        assert e["text"] not in out and "mayday" not in out.lower()


def test_positions_stripped():
    for t in ["Q6BUG>APRS:=5200.00N/02100.00E-beacon", "at 52.23000, 21.01000 now", "=/5L!!<*e7>7P[ hi"]:
        out = mb.format_alert(ev(kind="packet", text=t))
        assert "[position]" in out and "5200.00N" not in out and "52.23" not in out and "<*e7" not in out


def test_406_refused_both_ways():
    with pytest.raises(mb.Skip):
        mb.format_alert(ev(freq=406_028_000))
    with pytest.raises(mb.Skip):
        mb.encode_result("d", 1, NOW, 406_028_000)
    with pytest.raises(mb.Skip):
        mb.decode_result(f"AOS1;d;1;{int(NOW)};406028;;", "!0000000a", {"!0000000a": 5}, {}, {}, NOW)


class FakeRadio(mb.DryRunTransport):
    live = True

    def send_text(self, text, channel=None):
        self.sent.append((text, channel))


def run(events, **kw):
    radio, state, waits = FakeRadio(), kw.pop("state", {}), []
    args = dict(state=state, channel=1, now=lambda: NOW, sleep=waits.append, log=lambda m: None)
    args.update(kw)
    mb.send_events(events, radio, **args)
    return radio, state, waits


def test_live_policy():
    radio, state, waits = run([ev(), ev(id="2-0"), ev(id="old", time="2026-12-23T09:00:00Z"),
                               ev(id="h", help=True), {"id": "broken"}])
    assert [c for _, c in radio.sent] == [1, 1]
    assert state["sent"] == ["1-0", "2-0"] and waits == [60.0]
    assert run([ev()], state=state)[0].sent == []
    assert len(run([ev(id="h", help=True)], allow_help=True)[0].sent) == 1
    assert len(run([ev(id=str(i)) for i in range(20)])[0].sent) == 5
    with pytest.raises(mb.Skip):
        run([ev()], sample=True)


def test_cli_dry_run_and_sample_refusal(capsys, tmp_path):
    path = ROOT / "tests/comms-page/fixture.json"
    assert mb.main(["send", str(path), "--id", "16000001-0"]) == 0
    assert "[dry run" in capsys.readouterr().out
    assert mb.main(["send", str(path), "--send", "--channel", "1", "--state", str(tmp_path / "s")]) == 2
    with pytest.raises(SystemExit):
        mb.main(["send", str(path), "--send"])  # no channel
    assert mb.main(["encode", "--kind", "voice", "--norad", "1", "--text", "mayday", "--send", "--channel", "1"]) == 2


def test_round_trip_station_from_allowlist():
    msg = mb.encode_result("morse", 28895, NOW - 60, 437463000, 0.83, "HI DE SP5XYZ; 73")
    sats, stations = mb.load_snapshot() if (ROOT / "web/data/snapshot.json").exists() else ({}, {})
    e = mb.decode_result(msg, "!a1b2c3d4", {"!a1b2c3d4": 37}, sats, stations, NOW)
    assert (e["kind"], e["norad"], e["station"], e["freq"], e["conf"]) == ("morse", 28895, 37, 437463000, 0.83)
    assert e["text"] == "HI DE SP5XYZ; 73" and e["callsigns"] == ["SP5XYZ"] and not e["help"] and e["live"] is False
    assert set(SAMPLE[0]) <= set(e)


@pytest.mark.parametrize("msg", ["hello", "AOS1;x;1;0;;;", "AOS1;m;abc;1;;;t", f"AOS1;m;1;{int(NOW) - 200000};;;t",
                                 f"AOS1;m;1;{int(NOW) + 9000};;;t", f"AOS1;m;-1;{int(NOW)};;;t",
                                 f"AOS1;m;1;{int(NOW)};;500;t", f"AOS1;m;1;{int(NOW)};;;" + "x" * 300])
def test_bad_messages_dropped(msg):
    with pytest.raises(mb.Skip):
        mb.decode_result(msg, "!0000000a", {"!0000000a": 5}, {}, {}, NOW)


def test_unknown_node_dropped():
    with pytest.raises(mb.Skip):
        mb.decode_result(mb.encode_result("carrier", 1, NOW), "!ffffffff", {}, {}, {}, NOW)


def test_listen_stdin_and_dedupe(monkeypatch, tmp_path):
    msg = mb.encode_result("morse", 28895, __import__("time").time(), text="TEST DE Q1ABC")
    inbox = tmp_path / "inbox.json"
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"!a1b2c3d4 {msg}\n!a1b2c3d4 {msg}\n!eeeeeeee {msg}\n"))
    assert mb.main(["listen", "--stdin", "--station-map", "!a1b2c3d4=37", "--inbox", str(inbox)]) == 0
    assert len(json.loads(inbox.read_text())["events"]) == 1


def test_real_meshtastic_library_accepts_payload(monkeypatch):
    """The real MeshInterface with no radio (noProto): capture what it would hand to the device."""
    mi = pytest.importorskip("meshtastic.mesh_interface")
    iface = mi.MeshInterface(noProto=True)
    packets = []
    monkeypatch.setattr(iface, "_sendPacket", lambda p, *a, **k: packets.append(p) or p)
    radio = mb.MeshtasticTransport(interface=iface)
    text = mb.format_alert(ev(text="ż" * 500), mb.PAYLOAD_MAX)
    radio.send_text(text, 1)
    assert packets[0].decoded.payload == text.encode() and packets[0].channel == 1
    with pytest.raises(Exception):
        iface.sendText("x" * (mb.PAYLOAD_MAX + 1))
    with pytest.raises(ValueError):
        radio.send_text("x" * 234, 1)
    with pytest.raises(ValueError):
        radio.send_text("x", None)


def test_receive_via_pubsub():
    pub = pytest.importorskip("pubsub.pub")
    iface, got = object(), []
    radio = mb.MeshtasticTransport(interface=iface)
    radio.subscribe(lambda *a: got.append(a))
    pub.sendMessage("meshtastic.receive.text", interface=iface,
                    packet={"fromId": "!a1b2c3d4", "channel": 1, "decoded": {"text": "AOS1;x"}})
    pub.sendMessage("meshtastic.receive.text", interface=object(), packet={"fromId": "!1", "decoded": {"text": "no"}})
    assert got == [("!a1b2c3d4", "AOS1;x", 1)]


# ---------- ingest/mesh.py ----------

def test_coarsening():
    for bits in (10, 12, 14):
        for v in (52.2297, -33.8688, 0.0001, -0.0001, 151.2093):
            c = mesh.coarsen(v, bits)
            assert abs(c - v) * 111_320 <= mesh.error_m(bits) + 1
            assert mesh.coarsen(c, bits) == c


def test_consent_precision_and_no_ids():
    now = 1_800_000_000
    out = mesh.from_records([
        {"lat": 52.2297123, "lng": 21.0122456, "precision_bits": 32, "consent": True, "id": "!deadbeef", "t": now},
        {"lat": 1, "lng": 1}, {"lat": 1, "lng": 1, "consent": "yes"},
        {"lat": 0, "lng": 0, "consent": True}, {"lat": 1, "lng": 1, "consent": True, "t": now - 30 * 86400}], now)
    assert len(out) == 1 and out[0]["precision_bits"] == 14 and out[0]["lat"] != 52.2297123
    assert "deadbeef" not in json.dumps(out)

