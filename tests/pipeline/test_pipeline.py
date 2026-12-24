"""Tests of comms/pipeline.py. Run: python3 -m unittest discover -s tests/pipeline -v   (standard library only)

LogicTest uses made-up recordings and fake interpreters. OutputTest checks a finished web/data/comms.json against
docs/comms-format.md and the snapshot; it is skipped where that git-ignored file is missing."""
import contextlib, copy, io, json, os, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from comms import pipeline as P

SNAP = {"satellites": [{"id": "AAAA-1", "norad": 1, "name": "TESTSAT"}]}
seg = lambda a, b, kind, snr=5.0, det="quieting": {"start": a, "end": b, "kind": kind, "snr_db": snr, "detector": det}
read = lambda a, b, text, conf=0.9, **k: {"start": a, "end": b, "text": text, "conf": conf, **k}


def ui_frame(src: str, info: bytes) -> bytes:
    addr = lambda c, last: bytes(ord(x) << 1 for x in c.ljust(6)) + bytes([0x60 | last])
    return addr("APRS", 0) + addr(src, 1) + b"\x03\xf0" + info


class LogicTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        (self.dir / "a.ogg").write_bytes(b"x")
        self.calls = []

    def go(self, outputs, mode="CW", tx="Mode U CW BEACON", freq=437_000_000, frames=(), budget=0, norad=1):
        """outputs: module -> list of segments, or an exception. frames: (HH-MM-SS, bytes)."""
        rec = {"file": str(self.dir / "a.ogg"), "mode": mode, "id": 7, "sat": "X", "norad": norad, "tx": tx, "freq": freq,
               "station": "S", "start": "2026-12-22T12:00:00Z", "end": "2026-12-22T12:10:00Z"}
        obs = {"id": 7, "ground_station": 42, "station_name": "S", "demoddata": []}
        for t, body in frames:
            name = f"data_7_2026-12-22T{t}"
            if body is not None:
                (self.dir / name).write_bytes(body)
            obs["demoddata"].append({"payload_demod": "https://example.org/" + name})

        def fake(module, audio, *args, cache=True):
            self.calls.append(module)
            r = outputs.get(module, [])
            if isinstance(r, Exception):
                raise r
            return {"segments": copy.deepcopy(r)}
        with mock.patch.object(P, "run_cli", fake), mock.patch.object(P, "FRAME_DIRS", [self.dir]), contextlib.redirect_stderr(io.StringIO()):
            return P.build([rec], {7: obs}, SNAP, budget)

    def test_morse_fields(self):
        d, rep = self.go({"activity": [seg(10, 20, "morse", 3.0)], "morse": [read(10.4, 19.9, "CQ DE JR5YGJ", wpm=20)]})
        e, = d["events"]
        self.assertEqual((e["id"], e["time"], e["duration_s"], e["kind"], e["sat"], e["sat_name"], e["station"], e["callsigns"], e["snr_db"], e["live"]),
                         ("7-m104", "2026-12-22T12:00:10Z", 9.5, "morse", "AAAA-1", "TESTSAT", 42, ["JR5YGJ"], 3.0, False))
        self.assertEqual(e["source"], "https://network.satnogs.org/observations/7/")
        self.assertEqual(rep["problems"], [])

    def test_reading_only_where_activity_agrees(self):
        d, rep = self.go({"activity": [seg(10, 20, "morse"), seg(100, 110, "morse")],
                          "morse": [read(11, 19, "XI"), read(300, 305, "EE T")]})
        self.assertEqual([(e["duration_s"], e["text"]) for e in d["events"]], [(10, ""), (8, "XI")])
        self.assertEqual(rep["recordings"]["7"]["morse"]["stray"][0]["text"], "EE T")

    def test_unsure_morse_gives_no_callsign_but_still_sos(self):
        d, _ = self.go({"activity": [seg(10, 20, "morse")], "morse": [read(10, 20, "SOS SOS DE JR5YGJ", conf=0.6)]})
        e, = d["events"]
        self.assertEqual((e["callsigns"], e["uncertain"], e["help"], e["help_terms"]), ([], True, True, ["sos"]))

    def test_no_callsigns_from_web_address_or_broken_letters(self):
        d, _ = self.go({"activity": [seg(10, 20, "morse")], "morse": [read(10, 20, "D UT1WWW.SPACE.T.U-TOKYO.AC.JP * I C3 7 E JR5YGJ")]})
        self.assertEqual(d["events"][0]["callsigns"], ["JR5YGJ"])

    def test_no_speech_on_a_beacon(self):
        self.go({"activity": [seg(10, 20, "carrier", 9.0)]})
        self.assertEqual(self.calls, ["activity"])

    def test_faint_voice_on_a_repeater(self):
        act = [seg(10, 20, "carrier", 2.5), seg(30, 40, "carrier", 1.0), seg(50, 60, "voice", 9.0)]
        d, _ = self.go({"activity": act, "speech": [read(11, 19, "hello there", lang="und")]}, mode="FM", tx="Mode V/U FM Voice")
        self.assertEqual([(e["kind"], e["text"]) for e in reversed(d["events"])], [("voice", "hello there"), ("carrier", ""), ("voice", "")])

    def test_wordless_voice_on_a_packet_channel_is_data(self):
        d, _ = self.go({"activity": [seg(10, 20, "voice")]}, mode="AFSK", tx="APRS")
        self.assertEqual(d["events"][0]["kind"], "data")

    def test_mayday_in_voice(self):
        d, _ = self.go({"activity": [seg(10, 20, "voice")], "speech": [read(10, 20, "mayday mayday mayday", lang="und")]}, mode="FM", tx="FM Voice")
        self.assertTrue(d["events"][0]["help"]); self.assertIn("mayday", d["events"][0]["help_terms"])

    def test_missing_module_is_reported(self):
        d, rep = self.go({"activity": [seg(10, 20, "morse")], "morse": P.Unavailable("comms/morse.py is missing")})
        self.assertEqual([(e["kind"], e["text"]) for e in d["events"]], [("morse", "")])
        self.assertIn("comms/morse.py is missing", rep["problems"][0])

    def test_packet_takes_the_burst_before_it(self):
        # the file time is a few seconds after the burst; a longer carrier has just started
        act = [seg(95.2, 95.7, "data", 9.4), seg(100.6, 102.8, "carrier", 5.0)]
        d, _ = self.go({"activity": act}, mode="AFSK", frames=[("12-01-40", ui_frame("Q1TST", b">hello"))])
        self.assertEqual([(e["kind"], e["duration_s"]) for e in d["events"]], [("carrier", 2.2), ("packet", 0.5)])
        p = d["events"][1]
        self.assertEqual((p["text"], p["conf"], p["snr_db"]), ("Q1TST: status: hello", None, 9.4))

    def test_binary_frames_make_one_data_event(self):
        d, _ = self.go({"activity": [seg(95, 99, "carrier", 1.5)]}, mode="FM", tx="Telemetry",
                       frames=[("12-01-37", b"\x03\x8b\x91\xff" * 9), ("12-01-38", b"\x03\x8b\x92\xff" * 9)])
        self.assertEqual([(e["kind"], e["frames"], e["text"]) for e in d["events"]], [("data", 2, "")])

    def test_frame_without_segment_and_frame_not_local(self):
        d, rep = self.go({}, mode="AFSK", frames=[("12-01-40", ui_frame("Q1TST", b">hello")), ("12-02-00", None)])
        self.assertEqual([(e["kind"], e["duration_s"], e["snr_db"]) for e in d["events"]], [("packet", 0.0, None)])
        self.assertEqual(rep["recordings"]["7"]["frames_not_local"], 1)

    def test_coordinates_are_withheld(self):
        d, _ = self.go({}, mode="AFSK", frames=[("12-01-40", ui_frame("Q1TST", b"!5213.55N/02100.10E-home"))])
        t = d["events"][0]["text"]
        self.assertIn("coordinates withheld", t); self.assertNotIn("52.2", t); self.assertIn("home", t)

    def test_never_fetches_from_an_unknown_host(self):
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("network used")):
            self.go({}, mode="AFSK", frames=[("12-02-00", None)], budget=5)

    def test_satellite_not_in_snapshot(self):
        d, rep = self.go({"activity": [seg(1, 2, "carrier")]}, norad=99)
        self.assertEqual((d["events"][0]["sat"], d["events"][0]["norad"], d["events"][0]["sat_name"]), ("", 99, "X"))
        self.assertIn("NORAD 99", rep["problems"][0])

    def test_run_cli_real_process(self):
        # a real child process: bad exit, bad JSON, good output and its cache
        (self.dir / "comms").mkdir(); mod = self.dir / "comms" / "activity.py"
        audio = self.dir / "a.ogg"
        with mock.patch.object(P, "ROOT", self.dir), mock.patch.object(P, "WORK", self.dir / "w"), mock.patch.dict(os.environ, {"AOSLOS_PY_ACTIVITY": sys.executable}):
            with self.assertRaisesRegex(P.Unavailable, "missing"): P.run_cli("activity", audio)
            mod.write_text("raise SystemExit('broken')")
            with self.assertRaisesRegex(P.Unavailable, "exited 1: broken"): P.run_cli("activity", audio)
            mod.write_text("print('no json')")
            with self.assertRaisesRegex(P.Unavailable, "not the agreed JSON"): P.run_cli("activity", audio)
            count = self.dir / "n"
            mod.write_text(f"import json\nopen({str(count)!r},'a').write('x')\nprint(json.dumps({{'segments': []}}))")
            self.assertEqual(P.run_cli("activity", audio), {"segments": []})
            P.run_cli("activity", audio); self.assertEqual(count.read_text(), "x")
            P.run_cli("activity", audio, cache=False); self.assertEqual(count.read_text(), "xx")

    def test_mask(self):
        m = lambda text, kind="voice", calls=(), mode="CW": P.mask({"text": text, "kind": kind, "callsigns": list(calls), "mode": mode})
        self.assertNotIn("Q1AA", m("Q1AA: Cq", "packet", ["Q1AA"]))
        self.assertNotIn("Q1AA", m("CQ DE Q1AA", "morse", ["Q1AA"], "FM"))
        self.assertNotIn("Q9", m("Q9 ABC hello"))
        self.assertEqual(m("JR5YGJ KOSEN-1", "morse", ["JR5YGJ"]), "JR5YGJ KOSEN-1")
        self.assertEqual(m("RS43S: SAT 1.2.3", "packet", ["RS43S"]), "RS43S: SAT 1.2.3")
        for t, calls in (("Q1AA: message to Q1BB: 73 from me", ["Q1AA", "Q1BB"]), ("Q1AA: ack to X: ack12", ["Q1AA"]), ("Q1AA via Q2DIG*: status: hello", ["Q1AA", "Q2DIG"])):
            self.assertNotIn("Q1AA", m(t, "packet", calls))

    def test_public_copy(self):
        d, _ = self.go({"activity": [seg(10, 20, "voice"), seg(30, 40, "carrier")], "speech": [read(10, 20, "this is SP5XYZ", lang="en")]}, mode="FM", tx="FM Voice")
        e, = P.public(d)["events"]
        self.assertEqual((e["kind"], e["text"], e["callsigns"], e["withheld"]), ("voice", "", [], True))

    def test_every_position_format_is_withheld(self):
        for t in ("}SP5AAA>APRS,TCPIP,N0CALL*:!5213.45N/02100.12E-home", "$GPGGA,123519,5213.450,N,02100.120,E,1,08", ">JO92 status 5213.45N/02100.12E",
                  "at 52.22970, 21.01220 now", "}Q1A>APRS*:=/5L!!<*e7>7P[ x", "home 52.2297N 21.0122E"):
            out = P.withhold_positions(t)
            self.assertIn("withheld", out, t); self.assertNotRegex(out, r"52[.1]|2100|5L!!", t)
        self.assertEqual(P.withhold_positions("SAT 3.95 V, 12.1 C, 0.004 A"), "SAT 3.95 V, 12.1 C, 0.004 A")

    def test_locators_minutes_and_contacts(self):
        for t, gone in (("Hello from X in JN76tk", "tk"), ("QTH JO62qm12 73", "qm"), ("at 52 deg 13.80 min N", "13.80"), ("52.23N 21.01E", "52.23"), ("52,2297 21,0122", "2297"),
                        ("mail me a.b@example.org", "example"), ("call +48 600 700 800", "600")):
            self.assertNotIn(gone, P.withhold_positions(t), t)
        self.assertIn("JN76", P.withhold_positions("in JN76tk"))
        self.assertEqual(P.withhold_positions("UT3E0AA003B S2 1D 00 00 00 telemetry #024: 141, 204, 001"), "UT3E0AA003B S2 1D 00 00 00 telemetry #024: 141, 204, 001")

    def test_removed_stays_out(self):
        d, _ = self.go({"activity": [seg(10, 20, "morse"), seg(30, 40, "morse")], "morse": [read(10, 20, "CQ DE JR5YGJ"), read(30, 40, "OTHER")]})
        ev, none = d["events"], {"observations": set(), "events": set(), "callsigns": set()}
        self.assertEqual(len(P.without_removed(ev, none)), 2)
        self.assertEqual(P.without_removed(ev, {**none, "callsigns": {"JR5YGJ"}}), [])          # the whole recording
        self.assertEqual(P.without_removed(ev, {**none, "observations": {7}}), [])
        self.assertEqual(len(P.without_removed(ev, {**none, "events": {ev[0]["id"]}})), 1)
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "removed.json"; f.write_text('{"observations": [7]}')
            with mock.patch.object(P, "REMOVED", f):
                self.assertEqual(self.go({"activity": [seg(10, 20, "morse")]})[0]["events"], [])   # and after a rebuild
            f.write_text("{broken")
            with mock.patch.object(P, "REMOVED", f), self.assertRaises(ValueError):
                P.removed()

    def test_seven_days(self):
        now = P.parse_time("2026-12-24T12:00:00Z")
        self.assertEqual([e["time"] for e in P.recent_only([{"time": "2026-12-17T12:00:01Z"}, {"time": "2026-12-17T11:59:59Z"}], now)], ["2026-12-17T12:00:01Z"])

    def test_no_callsigns_from_speech(self):
        d, _ = self.go({"activity": [seg(10, 20, "voice")], "speech": [read(10, 20, "this is SP5XYZ", lang="en")]}, mode="FM", tx="FM Voice")
        self.assertEqual(d["events"][0]["callsigns"], [])

    def test_voice_is_always_uncertain(self):
        d, _ = self.go({"activity": [seg(10, 20, "voice")], "speech": [read(10, 20, "hello there", conf=0.95, lang="en")]}, mode="FM", tx="FM Voice")
        self.assertTrue(d["events"][0]["uncertain"])

    def test_ids_do_not_move_when_another_event_appears(self):
        one, _ = self.go({"activity": [seg(30, 40, "carrier")]})
        two, _ = self.go({"activity": [seg(10, 20, "carrier"), seg(30, 40, "carrier")]})
        self.assertIn(one["events"][0]["id"], [e["id"] for e in two["events"]])

    def test_nan_becomes_null(self):
        d, _ = self.go({"activity": [seg(10, 20, "carrier", float("nan"))]})
        self.assertIsNone(d["events"][0]["snr_db"])
        P.write_json(self.dir / "x.json", d)

    def test_a_failed_interpreter_does_not_replace_the_feed(self):
        out = self.dir / "comms.json"; out.write_text("good")
        idx = self.dir / "i.json"; idx.write_text('[{"id": 1}]')
        with mock.patch.object(P, "build", lambda *a: ({"generated": "", "events": []}, {"problems": ["x"], "incomplete": True, "recordings": {}})), \
                mock.patch.object(P, "SNAPSHOT", idx), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(P.main(["--index", str(idx), "--out", str(out), "--report", str(self.dir / "r.json")]), 1)
            with self.assertRaises(SystemExit): P.main(["--only", "1"])
            with self.assertRaises(SystemExit): P.main(["--index", str(idx), "--only", "5", "--out", str(out)])
        self.assertEqual(out.read_text(), "good")
        self.assertTrue((self.dir / "comms.incomplete.json").exists())


@unittest.skipUnless(P.OUT.exists() and P.SNAPSHOT.exists() and P.INDEX.exists(), "no web/data/comms.json here")
class OutputTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = json.loads(P.OUT.read_text())
        s = json.loads(P.SNAPSHOT.read_text())
        cls.sats, cls.stations = {x["id"]: x for x in s["satellites"]}, {x["id"] for x in s["stations"]}
        cls.index = {r["id"]: r for f in (P.INDEX, P.ROOT / "data/recordings/index.json") if f.exists() for r in json.loads(f.read_text())}

    def test_format(self):
        num, types = (int, float), {"id": str, "time": str, "duration_s": (int, float), "kind": str, "sat": str, "norad": int, "sat_name": str,
            "station": int, "station_name": str, "freq": int, "mode": str, "text": str, "lang": str, "callsigns": list, "help": bool, "help_terms": list, "live": bool, "source": str}
        P.parse_time(self.d["generated"])
        ev = self.d["events"]
        self.assertGreater(len(ev), 0)
        self.assertEqual(len({e["id"] for e in ev}), len(ev))
        self.assertEqual([e["time"] for e in ev], sorted((e["time"] for e in ev), reverse=True))
        for e in ev:
            with self.subTest(e["id"]):
                for k, t in types.items():
                    self.assertIsInstance(e[k], t, k)
                self.assertIn(e["kind"], ("voice", "morse", "packet", "data", "carrier"))
                if e["kind"] == "voice" and e["text"]: self.assertTrue(e["uncertain"])
                if e["conf"] is None: self.assertEqual(e["kind"], "packet")
                else: self.assertTrue(0 <= e["conf"] <= 1)
                self.assertTrue(e["snr_db"] is None or isinstance(e["snr_db"], num))
                if e["kind"] in ("data", "carrier"): self.assertEqual(e["text"], "")
                if e["kind"] == "packet": self.assertTrue(e["text"])
                self.assertEqual(e["help"], bool(e["help_terms"]))
                self.assertEqual(self.sats[e["sat"]]["norad"], e["norad"])
                self.assertIn(e["station"], self.stations)
                r = self.index[int(e["id"].split("-")[0])]
                self.assertTrue(r["start"] <= e["time"] <= r["end"])


@unittest.skipUnless(P.INDEX.exists() and P.SNAPSHOT.exists(), "no fixture recordings here")
class FixtureTest(unittest.TestCase):
    """The real interpreters over the 26 fixture recordings (some minutes the first time, then cached)."""
    def test_known_contents(self):
        with contextlib.redirect_stderr(io.StringIO()):
            d, rep = P.build(json.loads(P.INDEX.read_text()), P.load_observations(P.INDEX.parent), json.loads(P.SNAPSHOT.read_text()))
        self.assertEqual(rep["problems"], [])
        texts = {}
        for e in d["events"]:
            texts[e["norad"]] = texts.get(e["norad"], "") + "\n" + e["text"]
        self.assertIn("JR5YGJ KOSEN-1", texts[49402])
        self.assertIn("JQ1YGU SEEDS", texts[32791])
        self.assertIn("WWW.SPACE.T.U-TOKYO.AC.JP", texts[27848])
        self.assertIn("listening on the ISS", texts[25544])
        self.assertIn("6C Bravo Satelit Indonesia", texts[40931])
        self.assertFalse(texts[27607].strip(), "the SO-50 fixtures hold only noise")


if __name__ == "__main__":
    unittest.main()
