"""Tests for interp.telemetry. Run with the telemetry venv:
   .venvs/telemetry/bin/python -m unittest discover -s tests/telemetry -v
Beacon strings below are what was really received on 22 Dec 2026 unless a comment says otherwise."""
import json
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from interp import telemetry as t  # noqa: E402

FRAMES = ROOT / "data" / "frames"
SEEDS = ("JQ1YGU SEEDS G4 348FE4C4 CED FFD 072 FD7 294 007 000 000 7C3 750 88F 82C 11 "
         "0003 {} 0004 0004 42E6 6E 40 34")


def frame(name):
    p = FRAMES / name
    if not p.exists():
        raise unittest.SkipTest(f"frame not cached: {name}")
    return p.read_bytes()


class Beacons(unittest.TestCase):
    def test_xi4_against_format_page(self):
        r = t.decode_bytes("co57", b"UT43B4300")
        self.assertTrue(r["ok"], r)
        # page: 8-bit ADC, 4.77 V full scale, voltages divided by 4 before the ADC
        self.assertAlmostEqual(r["fields"]["batt_v"], 0x3B * 4.77 * 4 / 255, places=3)
        self.assertAlmostEqual(r["fields"]["sol_v"], 0x43 * 4.77 * 4 / 255, places=3)

    def test_xi4_wrong_upstream_panel_temperatures_are_left_out(self):
        r = t.decode_bytes("co57", b"UT6B7998A9935")
        vals = t.tidy("co57", r["fields"])
        self.assertIn("plus_x_t", vals)
        for k in ("plus_y_t", "minus_y_t", "plus_z_t"):
            self.assertIn(k, r["fields"])      # still there upstream; if this fails, re-check WRONG_FIELDS
            self.assertNotIn(k, vals)

    def test_incomplete_or_garbled_beacons_are_refused(self):
        for dec, text in (("co57", "UT43B43"), ("co57", "UT43B43000"), ("co57", "UT43740*T E"),
                          ("co57", "UT1WWW.SPACE.T.U-TOKYO.AC.JP"),
                          ("co65", "CUTE 88 C E EET D F E"), ("co65", "CUTE 87 CC AA 90 3C 30 2D 85 4C 34 *"),
                          ("co66", SEEDS.format("002")), ("co66", SEEDS.format("**0*")), ("stars", "EE E E E")):
            self.assertFalse(t.decode_bytes(dec, text.encode())["ok"], (dec, text))

    def test_seeds_against_format_pdf(self):
        f = t.decode_bytes("co66", SEEDS.format("0002").encode())["fields"]
        self.assertEqual(f["satellite_time"], 0x348FE4C4 // 2)
        self.assertAlmostEqual(f["batteries_voltage"], 5 * 0xCED / 4096, places=3)
        x = 5 * 0x82C / 4096
        self.assertAlmostEqual(f["receiver_temperature"], -0.062626 * x * x - 38.305 * x + 126.89, places=3)
        self.assertEqual((f["mpu_reset_times_fmr"], f["cw_transmission_count"], f["uplink_count"]), (2, 0x42E6, 0x6E))

    def test_unreadable_character_drops_only_the_field_it_touches(self):
        whole = t.decode_bytes("co66", SEEDS.format("0002").encode())["fields"]
        r = t.decode_bytes("co66", SEEDS.format("0*02").encode())
        self.assertEqual(r["lost"], ["mpu_reset_times_fmr", "whole_beacon_ascii"])
        for k, v in r["fields"].items():
            self.assertEqual(v, whole[k], k)

    def test_two_independent_paths_agree_on_cute(self):
        """AFSK frame 15:49 UTC and Morse beacon 18:55 UTC, different stations and demodulators."""
        a = t.decode_bytes("co65", frame("AFSK_32785_data_15713966_2026-12-22T15-49-24"))["fields"]
        b = t.decode_bytes("co65", b"CUTE 87 CB AC 92 3C 30 2D 84 42 32 17")["fields"]
        self.assertEqual(set(a), set(b))
        self.assertEqual(a["v5"], b["v5"])
        self.assertLess(abs(a["v_batt"] - b["v_batt"]), 0.1)


class Frames(unittest.TestCase):
    def test_origamisat2_is_physically_consistent(self):
        f = t.decode_bytes("origamisat2", frame("AFSK_68795_data_15706992_2026-12-22T07-20-50"))["fields"]
        self.assertAlmostEqual(sum(f[f"quat_{a}"] ** 2 for a in "xyzw"), 1, places=2)
        r = math.dist((0, 0, 0), [f[f"pos_{a}"] for a in "xyz"]) / 1000
        v = math.dist((0, 0, 0), [f[f"vel_{a}"] for a in "xyz"]) / 1000
        self.assertAlmostEqual(v, math.sqrt(398600.4 / r), delta=0.1)      # near-circular orbit
        self.assertAlmostEqual(f["adcs_time_jd"], f["onboard_unix_time"] / 86400 + 2440587.5, places=2)

    def test_lapan_a2_counter_matches_packet_text(self):
        f = t.decode_bytes("io86", frame("AFSK_40931_data_15703807_2026-12-22T15-53-19_0"))["fields"]
        self.assertEqual((f["counter"], f["analog1"], f["analog2"], f["analog3"]), (156, 144, 196, 253))

    def test_user_message_is_recognised_as_relayed(self):
        r = t.decode_bytes("ax25monitor", frame("AFSK_59112_data_15708222_2026-12-22T17-41-32"))
        self.assertTrue(r["ok"] and t.is_relayed(r["fields"]))

    def test_empty_noise_and_unknown_decoder(self):
        self.assertFalse(t.decode_bytes("co65", b"")["ok"])
        self.assertFalse(t.decode_bytes("origamisat2", bytes(range(20)))["ok"])
        self.assertIn("no decoder", t.decode_bytes("nosuchsat", b"x")["error"])


class Output(unittest.TestCase):
    def test_newest_value_per_field(self):
        def rec(time, **v):
            return {"time": time, "values": v, "suspect": [], "units": {}, "header": {"src_callsign": "X"}}
        g = t.newest_values([rec("1", a=1, b=1), rec("3", a=3), rec("2", b=2)])
        self.assertEqual([(x["time"], x["values"]) for x in g], [("3", {"a": 3}), ("2", {"b": 2})])
        self.assertNotIn("header", g[0])

    def test_suspect(self):
        self.assertEqual(t.suspects("co57", {"batt_t_ut4": -77.1, "batt_v": 4.4}), ["batt_t_ut4"])

    def test_refuses_api_and_foreign_urls(self):
        for u in ("https://db.satnogs.org/api/telemetry/", "https://example.org/x"):
            with self.assertRaises(ValueError):
                t.download({"id": 1}, u, [])

    def test_sample_file_has_no_user_traffic(self):
        p = ROOT / "web" / "data" / "telemetry.sample.json"
        s = json.loads(p.read_text())
        self.assertTrue(s["sample"])
        self.assertNotIn("station_name", p.read_text())
        for e in s["satellites"]:
            self.assertIn(e["status"], ("decoded", "no_decoder"))
            for rec in ([e["latest"]] if e["latest"] else []):
                self.assertFalse(t.is_relayed(rec["header"]))


if __name__ == "__main__":
    unittest.main()
