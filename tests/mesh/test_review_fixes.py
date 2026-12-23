"""Cases found in review on 23 Dec 2026."""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tools"), str(ROOT / "ingest")]
import mesh, mesh_bridge as B  # noqa: E402

NOW = 1_800_000_000


class Live(B.DryRunTransport):
    live = True


def ev(i, t=NOW - 60, **kw):
    return {"id": str(i), "kind": "morse", "time": B.iso(t), "sat_name": "X", "station_name": "S", "text": "BEACON", "conf": 0.9, **kw}


def send(events, **kw):
    t = Live()
    B.send_events(events, t, state={}, channel=1, now=lambda: NOW, sleep=lambda s: None, log=lambda m: None, **kw)
    return [x[0] for x in t.sent]


def test_malformed_events_are_skipped():
    assert len(send([{"time": None}, "x", None, ev(1, text=5), ev(2)])) <= 2 and send([None, ev(2)])


def test_text_goes_before_bare_notices_and_future_is_refused():
    out = send([*(ev(i, NOW - 600, kind="carrier", text="") for i in range(9)), ev("t")])
    assert "BEACON" in out[0] and len(out) == 5
    assert send([ev(1, NOW + 86400)]) == []


def test_distress_words_never_go_on_the_air():
    m = B.encode_result("voice", 1, NOW, text="mayday mayday sinking")
    assert "mayday" not in m and "sinking" not in m
    e = B.decode_result(m, "!a1b2c3d4", {"!a1b2c3d4": 1}, {}, {}, now=NOW)
    assert e["help"] is True


def test_damaged_inbox_is_set_aside(tmp_path):
    p = tmp_path / "inbox.json"; p.write_text("{bad")
    assert B.add_to_inbox(p, ev(1)) and json.loads(p.read_text())["events"] and p.with_suffix(".bad").exists()


def test_nodes_without_a_usable_time_are_dropped():
    r = {"lat": 52.2, "lng": 21.0, "consent": True}
    assert [len(mesh.from_records([{**r, "t": t}], NOW)) for t in (NOW, None, "2020-01-01", float("nan"), NOW - 9e6)] == [1, 0, 0, 0, 0]
