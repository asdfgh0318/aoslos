"""python3 -m unittest discover -s tests/interpreters -v   (standard library; node needed for one test)"""
import json
import pathlib
import subprocess
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build  # noqa: E402

ROOT = HERE.parents[1]
SNAP = json.loads(build.SNAPSHOT.read_text())
TABLE = json.loads(build.OUT.read_text())
ACTIVE = [(s, t) for s in SNAP["satellites"] for t in s["tx"] if t["active"]]
KINDS = {"voice", "morse", "packet text", "telemetry", "image", "navigation", "unknown"}
INTERPRETERS = {"speech", "morse", "packets", "telemetry", "images", "nav", "none"}


def c(mode, d, dl=437e6, decoder=False, name="X", type_="Transmitter"):
    return build.classify(TABLE, {"decoder": decoder, "name": name}, {"mode": mode, "d": d, "dl": dl, "type": type_})


class Table(unittest.TestCase):
    def test_every_active_mode_present_and_explained(self):
        names = {t["mode"] or build.NONE_MODE for _, t in ACTIVE}
        self.assertEqual(names, set(TABLE["modes"]))
        self.assertEqual(names - set(build.M), set())
        for n, e in TABLE["modes"].items():
            self.assertIn(e["kind"], KINDS, n)
            self.assertIn(e["interpreter"], INTERPRETERS, n)
            self.assertIn(e["status"], ("built", "none yet"), n)
            self.assertEqual(e["status"] == "built", e["count"]["covered"] > 0, n)
            self.assertTrue(e["explain"] and "\n" not in e["explain"], n)

    def test_counts_match_snapshot(self):
        for n, e in TABLE["modes"].items():
            rows = [(s, t) for s, t in ACTIVE if (t["mode"] or build.NONE_MODE) == n]
            self.assertEqual(e["count"]["transmitters"], len(rows), n)
            self.assertEqual(e["count"]["satellites"], len({s["id"] for s, _ in rows}), n)
        self.assertEqual(TABLE["totals"]["transmitters"], len(ACTIVE))

    def test_json_is_current(self):
        self.assertEqual(TABLE, json.loads(json.dumps(build.build())), "run tests/interpreters/build.py")

    def test_rules(self):
        self.assertEqual(c("FM", "S-band telemetry", 2.2e9)["kind"], "telemetry")
        self.assertEqual(c("FM", "Mode S - Transmitter", 2.2e9)["kind"], "unknown")
        self.assertEqual(c("FM", "Mode V/U - FM Voice Repeater")["status"], "built")
        self.assertEqual(c("FMN", "VHF-1 Soyuz Communication - FMN", 121.75e6)["status"], "none yet")
        self.assertEqual(c("USB", "carrier wave")["kind"], "unknown")
        self.assertEqual(c("CW", "CW Beacon")["status"], "built")
        self.assertEqual(c("BPSK", "Telemetry", decoder=True)["status"], "built")
        self.assertEqual(c("BPSK", "Telemetry")["status"], "none yet")
        self.assertEqual(c("LoRa", "Mode U - LoRa", decoder=True)["status"], "none yet")
        self.assertEqual(c("LRPT", "LRPT", 137.9e6, name="METEOR M2-3")["status"], "built")
        self.assertEqual(c("HRPT", "HRPT", 1.7e9)["status"], "none yet")
        self.assertEqual(c("SSTV", "SSTV - Robot 72")["status"], "none yet")
        self.assertEqual(c("PSK31", "Orbiter PSK31")["interpreter"], "none")
        self.assertEqual(c("NEW-MODE", "something")["kind"], "unknown")

    def test_distress_relays_are_left_alone(self):
        for mode, d in (("BPSK", "SARSAT L-Band"), ("FM", "SARSAT - L-Band"), ("FM", "BDS MEOSAR - RHCP 48 dBm"),
                        ("FM", "Mode L SARSAT to LUT")):
            r = c(mode, d, 1.5e9, decoder=True)
            self.assertEqual((r["kind"], r["interpreter"], r["status"]), ("unknown", "none", "none yet"), d)

    def test_javascript_agrees_with_python_on_every_transmitter(self):
        js = """
const fs = require('fs');
const m = require(process.argv[1]);
const table = JSON.parse(fs.readFileSync(process.argv[2])), snap = JSON.parse(fs.readFileSync(process.argv[3]));
const out = [];
for (const s of snap.satellites) for (const t of s.tx) out.push(m.classify(table, s, t));
const x = m.matrix(table, snap.satellites);
process.stdout.write(JSON.stringify({ out, total: x.total, covered: x.covered, order: x.modes.map((r) => r.key) }));
"""
        r = subprocess.run(["node", "-e", js, str(ROOT / "web/modules/interpreters.js"), str(build.OUT), str(build.SNAPSHOT)],
                           capture_output=True, text=True, check=True)
        got = json.loads(r.stdout)
        want = [build.classify(TABLE, s, t) for s in SNAP["satellites"] for t in s["tx"]]
        diff = [i for i, (a, b) in enumerate(zip(got["out"], want)) if a != b]
        self.assertEqual(len(got["out"]), len(want))
        self.assertEqual(diff, [])
        self.assertEqual((got["total"], got["covered"]), (TABLE["totals"]["transmitters"], TABLE["totals"]["covered"]))
        self.assertEqual(got["order"], list(TABLE["modes"]))


if __name__ == "__main__":
    unittest.main()
