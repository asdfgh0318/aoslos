"""Offline tests of ingest/nav.py (synthetic records, no network)."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ingest"))
import nav  # noqa: E402

NOW = 1_800_000_000.0
ARGS = argparse.Namespace(lat=52.0, lon=19.0, radius=250)


def sonde(**kw):
    return {"serial": "S1", "lat": 50.0, "lon": 20.0, "alt": 1000.4, "time_received": nav.iso(NOW - 10),
            "type": "RS41", "frequency": 404.1, "uploader_callsign": "SECRET", "uploader_position": "1,2", **kw}


def test_sondes_fields_and_privacy():
    [i] = nav.parse_sondes([sonde()], NOW)
    assert (i["id"], i["alt"], i["freq_mhz"], i["type"]) == ("S1", 1000, 404.1, "RS41")
    assert "SECRET" not in json.dumps(i) and "1,2" not in json.dumps(i)


def test_sondes_reject_bad_old_and_duplicate():
    bad = [sonde(lat=None), sonde(lat=0, lon=0), sonde(lat=91), sonde(lat="50"), sonde(serial=""),
           sonde(time_received=nav.iso(NOW - 7200)), sonde(time_received="yesterday"), "junk"]
    assert nav.parse_sondes(bad, NOW) == []
    out = nav.parse_sondes([sonde(alt=5), sonde(alt=9, time_received=nav.iso(NOW - 1)), sonde(alt=7)], NOW)
    assert [i["alt"] for i in out] == [9]


def plane(**kw):
    return {"hex": "abc123", "lat": 52.0, "lon": 19.0, "alt_baro": 1000, "gs": 100, "flight": "LOT123  ",
            "r": "SP-XXX", "squawk": "7700", "emergency": "general", "seen_pos": 1, **kw}


def test_aircraft_units_and_what_is_dropped():
    [i] = nav.parse_aircraft({"now": NOW * 1000, "ac": [plane()]}, NOW)
    assert (i["alt"], i["speed"], i["call"]) == (305, 51.4, "LOT123")
    text = json.dumps(i)
    assert "SP-XXX" not in text and "7700" not in text and "general" not in text
    [p] = nav.parse_aircraft({"now": NOW * 1000, "ac": [plane(flight="SPABC", alt_baro="ground")]}, NOW)
    assert "call" not in p and p["alt"] == 0  # a registration used as callsign is not kept
    hidden = [plane(dbFlags=4), plane(dbFlags=8), plane(dbFlags=9), plane(seen_pos=300), plane(hex="~abc12"), plane(lat=None)]
    assert nav.parse_aircraft({"now": NOW * 1000, "ac": hidden}, NOW) == []


def ship(mmsi=230000001, nav_stat=0, t=NOW - 30, sog=10.0, cog=360.0):
    return {"mmsi": mmsi, "geometry": {"coordinates": [25.0, 60.0]},
            "properties": {"navStat": nav_stat, "sog": sog, "cog": cog, "timestampExternal": t * 1000}}


def test_ships_filters():
    vessels = [{"mmsi": 230000001, "name": "CARGO ONE ", "shipType": 70},
               {"mmsi": 230000002, "name": "PRIVATE YACHT", "shipType": 36},
               {"mmsi": 230000003, "shipType": 37}]
    features = [ship(), ship(230000002), ship(230000003), ship(970000001), ship(972000001), ship(974000001),
                ship(111230001), ship(230000004, nav_stat=14), ship(230000005, t=NOW - 3600)]
    [i] = nav.parse_ships({"features": features}, vessels, NOW)
    assert (i["id"], i["name"], i["type"], i["lat"], i["lng"], i["speed"]) == ("230000001", "CARGO ONE", "cargo", 60.0, 25.0, 5.1)
    assert "heading" not in i  # 360 means "not available" in AIS
    [j] = nav.parse_ships({"features": [ship(sog=102.3, cog=10)]}, vessels, NOW)
    assert "speed" not in j and j["heading"] == 10


def test_trails_grow_are_capped_and_expire():
    def at(t, lat):
        return {"id": "a", "lng": 1.0, "lat": lat, "alt": 0, "t": t}
    old = []
    for k in range(200):
        old = nav.merge_trails(old, [at(int(NOW) + k * 20, 50 + k / 1000)], NOW + k * 20, 10**6)
    assert len(old[0]["trail"]) == nav.TRAIL_MAX
    same = nav.merge_trails(old, [at(old[0]["trail"][-1][3] + 100, old[0]["trail"][-1][1])], NOW + 5000, 10**6)
    assert len(same[0]["trail"]) == nav.TRAIL_MAX and same[0]["trail"][-1] == old[0]["trail"][-1]  # not moved
    late = nav.merge_trails(same, [at(int(NOW) + 10**5, 51.0)], NOW + 10**5, 3600)
    assert len(late[0]["trail"]) == 1


def test_interval_guard_and_failure_keep_old_data(monkeypatch):
    calls = []

    def fake(args, now):
        calls.append(now)
        raise OSError("down")

    monkeypatch.setitem(nav.FETCH, "sondes", fake)
    old = {"fetched": int(NOW - 100), "items": [{"id": "x"}]}
    assert nav.update_layer("sondes", old, ARGS, NOW)["items"] == old["items"] and not calls
    out = nav.update_layer("sondes", old, ARGS, NOW + 4000)
    assert calls and out["items"] == old["items"] and out["error"].startswith("OSError")
    assert nav.update_layer("sondes", None, ARGS, NOW)["items"] == []


def test_mqtt_framing():
    body = nav.mqtt_str("batch") + json.dumps([sonde()]).encode() + b" " * 20000
    packet = nav.mqtt_packet(0x30, body)
    packets, rest = nav.mqtt_split(packet + packet[:7])
    assert len(packets) == 1 and rest == packet[:7]
    assert json.loads(nav.mqtt_publish_payload(*packets[0]))[0]["serial"] == "S1"
    assert nav.mqtt_split(b"\x30\xff") == ([], b"\x30\xff")


def test_fold_sondes(monkeypatch):
    monkeypatch.setattr(nav.time, "time", lambda: NOW)
    state = {}
    assert nav.fold_sondes(state, json.dumps([sonde(time_received=nav.iso(NOW - 60))])) == 1
    nav.fold_sondes(state, json.dumps(sonde(lat=50.1, time_received=nav.iso(NOW - 5))))
    nav.fold_sondes(state, json.dumps(sonde(lat=49.0, time_received=nav.iso(NOW - 30))))  # out of order
    assert state["S1"]["lat"] == 50.1 and len(state["S1"]["trail"]) == 2
    assert nav.fold_sondes(state, b"not json") == 0


def test_committed_sample():
    doc = json.loads((ROOT / "web/data/nav.sample.json").read_text())
    assert doc["sample"] and set(doc["layers"]) == set(nav.LAYERS)
    for name, layer in doc["layers"].items():
        assert layer["license"] == nav.LAYERS[name]["license"] and 0 < len(layer["items"]) <= 8
    text = json.dumps(doc)
    assert "uploader" not in text and "squawk" not in text
