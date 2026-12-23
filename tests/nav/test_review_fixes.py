"""Cases found in review on 23 Dec 2026."""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ingest"))
import nav  # noqa: E402

NOW = 1_800_000_000


def ac(**kw):
    return {"hex": "abc123", "lat": 52, "lon": 21, "seen_pos": 1, "alt_baro": 30000, "t": "A320", **kw}


def test_towers_vehicles_and_broken_entries_are_not_aircraft():
    doc = {"now": NOW * 1000, "ac": [None, ac(), ac(hex="abc124", t="TWR"), ac(hex="abc125", t="GND"), ac(hex="abc126", category="C2"), {"lat": []}]}
    assert [i["id"] for i in nav.parse_aircraft(doc, NOW)] == ["abc123"]


def test_ships_of_unknown_type_are_dropped():
    f = {"mmsi": 230000001, "geometry": {"coordinates": [21, 59]}, "properties": {"timestampExternal": NOW * 1000}}
    assert nav.parse_ships({"features": [f, None]}, [], NOW) == []
    assert len(nav.parse_ships({"features": [None, f]}, [{"mmsi": 230000001, "shipType": 70}], NOW)) == 1


def test_sonde_with_a_list_as_serial_is_skipped():
    assert nav.fold_sondes({}, json.dumps([{"serial": [1], "lat": 1, "lon": 1}])) == 1


def test_no_file_when_nothing_was_fetched(tmp_path, monkeypatch):
    def fail(*a): raise OSError("offline")
    monkeypatch.setattr(nav, "FETCH", {k: fail for k in nav.FETCH})
    for body in (None, "{}", "[]"):
        out = tmp_path / "nav.json"
        if body: out.write_text(body)
        assert nav.main(["--out", str(out)]) == 1
        assert not out.exists() or out.read_text() == body
