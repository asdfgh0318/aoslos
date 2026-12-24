import sys, unittest
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from comms import fetch as F

NOW = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
HOST = F.FRAME_HOSTS[0]


def obs(i, mode="CW", norad=1, hour=10, tx="beacon", freq=437_000_000, **kw):
    return {"id": i, "transmitter_mode": mode, "norad_cat_id": norad, "start": f"2026-12-24T{hour:02}:00:00Z", "end": f"2026-12-24T{hour:02}:10:00Z",
            "payload": HOST + f"{i}.ogg", "transmitter_description": tx, "observation_frequency": freq, **kw}


class Choose(unittest.TestCase):
    def pick(self, *o, have=(), limit=15):
        return [x["id"] for x in F.choose(list(o), set(have), NOW, 7, limit)]

    def test_voice_first_then_morse_then_other(self):
        self.assertEqual(self.pick(obs(1, "FM", 1, tx="telemetry"), obs(2, "CW", 2), obs(3, "FM", 3, tx="FM Voice Repeater", freq=145_800_000)), [3, 2, 1])

    def test_two_stations_per_pass_and_nothing_twice(self):
        self.assertEqual(len(self.pick(obs(1), obs(2), obs(3), obs(4, hour=11), obs(5, hour=11), have={5})), 3)

    def test_refuses_foreign_hosts_missing_audio_old_and_odd_modes(self):
        self.assertEqual(self.pick(obs(1, payload="https://evil.example/x.ogg"), obs(2, payload=None), obs(3, end="2026-12-01T00:00:00Z"), obs(4, "../x")), [])

    def test_limit(self):
        self.assertEqual(len(self.pick(*(obs(i, norad=i) for i in range(1, 30)), limit=5)), 5)

    def test_voice_satellites(self):
        tx = {"active": True, "mode": "FM", "d": "FM Voice Repeater", "dl": 436_795_000}
        snap = {"satellites": [{"norad": 1, "tle": ["", ""], "tx": [tx]}, {"norad": 2, "tle": ["", ""], "tx": [{**tx, "active": False}]}, {"norad": 3, "tle": ["", ""], "tx": [{**tx, "dl": 2.2e9}]}]}
        self.assertEqual(F.voice_satellites(snap), [1])
