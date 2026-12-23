"""Tests for comms.packets. Run: python3 -m unittest discover -s tests/packets -v (from the repo root)."""

import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from comms import packets  # noqa: E402
from comms.distress import scan_frame  # noqa: E402

FRAMES = ROOT / "data" / "frames"

# Real frames received by SatNOGS stations, from satellites (not from private stations):
# ISS APRS beacon (RS0ISS, Mic-E) and LAPAN-A2 telemetry (YB0X-1).
ISS_HEX = ("60a060a0a66660a4a66092a6a6e082a0a4a682a86103f02776261c6c201c53495d41524953532d496e7465"
           "726e6174696f6e616c2053706163652053746174696f6e3d0d")
LAPAN_TLM_HEX = ("82a09ea86462e0b28460b04040e2a68e82a88a406103f054233032372c3134342c3139382c3235332c3030"
                 "302c3030302c3030303030303130")


def addr(call: str, ssid: int = 0, last: bool = False, h: bool = False) -> bytes:
    b = bytes((ord(c) << 1) for c in call.ljust(6))
    return b + bytes([0x60 | (ssid << 1) | (0x80 if h else 0) | (1 if last else 0)])


def ui(dst: str, src: str, info: bytes, via=(), dst_ssid=0, src_ssid=0) -> bytes:
    out = addr(dst, dst_ssid) + addr(src, src_ssid, last=not via)
    for i, v in enumerate(via):
        out += addr(v, 0, last=i == len(via) - 1, h=True)
    return out + b"\x03\xf0" + info


class TestAX25(unittest.TestCase):
    def test_iss_mic_e_real_frame(self):
        f = packets.parse_frame(ISS_HEX)
        self.assertEqual(f["kind"], "aprs")
        self.assertEqual(f["src"], "RS0ISS")
        self.assertEqual(f["dst"], "0P0PS3")
        self.assertEqual(f["via"], ["APRSAT"])
        a = f["aprs"]
        self.assertEqual(a["type"], "mic-e")
        self.assertAlmostEqual(a["lat"], 0.0055, places=4)
        self.assertAlmostEqual(a["lon"], 0.1667, places=4)
        self.assertEqual(a["mic_e_message"], "Special")
        self.assertFalse(a["emergency"])
        self.assertIn("ARISS-International Space Station", f["text"])

    def test_lapan_telemetry_real_frame(self):
        f = packets.parse_frame(LAPAN_TLM_HEX)
        self.assertEqual((f["kind"], f["src"], f["dst"], f["via"]), ("aprs", "YB0X-1", "APOT21", ["SGATE"]))
        self.assertEqual(f["aprs"]["type"], "telemetry")
        self.assertEqual(f["aprs"]["seq"], "027")
        self.assertEqual(f["aprs"]["values"], ["144", "198", "253", "000", "000"])

    def test_hex_text_file_same_as_binary(self):
        spaced = " ".join(ISS_HEX[i:i + 2].upper() for i in range(0, len(ISS_HEX), 2)).encode()
        f = packets.decode_bytes(spaced)
        self.assertTrue(f.get("hex_text"))
        self.assertEqual(f["src"], "RS0ISS")
        self.assertEqual(f["kind"], "aprs")

    def test_kiss_wrapped(self):
        raw = ui("APRS", "N0CALL", b">on the air")
        f = packets.decode_bytes(b"\xc0\x00" + raw + b"\xc0")
        self.assertEqual(f["kind"], "aprs")
        self.assertEqual(f["text"], "status: on the air")

    def test_digipeater_path_and_ssid(self):
        f = packets.decode_bytes(ui("APRS", "N0CALL", b">hi", via=["WIDE1", "ARISS"], src_ssid=9))
        self.assertEqual(f["src"], "N0CALL-9")
        self.assertEqual(f["via"], ["WIDE1*", "ARISS*"])

    def test_plain_ax25_text_not_aprs(self):
        raw = addr("CQ", 0) + addr("N0CALL", 0, last=True) + b"\x03\xf0" + b"hello from orbit\r"
        f = packets.decode_bytes(raw)
        # 'h' is not an APRS data type identifier
        self.assertEqual(f["kind"], "ax25")
        self.assertEqual(f["text"], "hello from orbit")

    def test_binary_ax25_payload_gives_hex(self):
        raw = addr("CQ") + addr("N0CALL", last=True) + b"\x03\xf0" + bytes(range(0, 40))
        f = packets.decode_bytes(raw)
        self.assertEqual(f["kind"], "ax25")
        self.assertEqual(f["text"], "")
        self.assertTrue(f["hex"].startswith("000102"))

    def test_cw_text_is_raw_text(self):
        f = packets.decode_bytes(b"DP0AIS DP0AIS 0DBM ")
        self.assertEqual(f["kind"], "raw")
        self.assertEqual(f["text"], "DP0AIS DP0AIS 0DBM")

    def test_cw_text_made_of_hex_letters_stays_text(self):
        f = packets.decode_bytes(b"EE E E E ")
        self.assertEqual((f["kind"], f["text"]), ("raw", "EE E E E"))

    def test_binary_blob_is_raw_hex(self):
        f = packets.decode_bytes(bytes.fromhex("9807b0c4b0d4861b35c6bbfb031aa5"))
        self.assertEqual(f["kind"], "raw")
        self.assertEqual(f["hex"], "9807b0c4b0d4861b35c6bbfb031aa5")
        self.assertEqual(f["text"], "")

    def test_truncated_frame_does_not_crash(self):
        for n in range(0, len(ISS_HEX) // 2):
            packets.parse_frame(ISS_HEX[: 2 * n])


class TestAPRS(unittest.TestCase):
    def test_uncompressed_position(self):
        f = packets.decode_bytes(ui("APRS", "N0CALL", b"!5213.80N/02100.60E-Test station"))
        a = f["aprs"]
        self.assertEqual(a["type"], "position")
        self.assertAlmostEqual(a["lat"], 52.23, places=4)
        self.assertAlmostEqual(a["lon"], 21.01, places=4)
        self.assertEqual(a["symbol"], "/-")
        self.assertEqual(a["comment"], "Test station")
        self.assertIn("52.2300N 21.0100E", f["text"])

    def test_timestamped_position_course_speed_altitude(self):
        a = packets.parse_aprs("@092345z4903.50N/07201.75W>088/036/A=001234 moving")
        self.assertEqual(a["timestamp"], "092345z")
        self.assertAlmostEqual(a["lat"], 49.05833, places=4)
        self.assertAlmostEqual(a["lon"], -72.02917, places=4)
        self.assertEqual(a["course"], 88)
        self.assertAlmostEqual(a["speed_kmh"], 66.7, places=1)
        self.assertAlmostEqual(a["alt_m"], 376.1, places=1)
        self.assertEqual(a["comment"], "moving")

    def test_compressed_position(self):
        a = packets.parse_aprs("!/5L!!<*e7>7P[")
        self.assertAlmostEqual(a["lat"], 49.5, places=4)
        self.assertAlmostEqual(a["lon"], -72.75, places=4)
        self.assertEqual(a["format"], "compressed")

    def test_message_with_number(self):
        f = packets.decode_bytes(ui("APRS", "N0CALL", b":N0CALL-2 :73 via sat{12"))
        a = f["aprs"]
        self.assertEqual((a["type"], a["addressee"], a["message"], a["msgno"]), ("message", "N0CALL-2", "73 via sat", "12"))
        self.assertEqual(f["text"], "message to N0CALL-2: 73 via sat")

    def test_ack_and_bulletin(self):
        self.assertEqual(packets.parse_aprs(":N0CALL   :ack12")["type"], "ack")
        self.assertEqual(packets.parse_aprs(":BLN1     :net tonight")["type"], "bulletin")

    def test_status(self):
        a = packets.parse_aprs(">  6C Bravo Satelit Indonesia")
        self.assertEqual(a["type"], "status")
        self.assertEqual(a["status"], "6C Bravo Satelit Indonesia")

    def test_object(self):
        a = packets.parse_aprs(";LEADER   *092345z4903.50N/07201.75W>088/036")
        self.assertEqual((a["type"], a["name"], a["alive"]), ("object", "LEADER", True))
        self.assertAlmostEqual(a["lat"], 49.05833, places=4)

    def test_mic_e_emergency(self):
        # Destination digits 0-9 in the first three places = message bits 000 = Emergency.
        info = bytes([0x60, 21 + 28, 0 + 28, 60 + 28, 0 + 28 + 80, 0 + 28, 0 + 28]) + b">/" + b"]test"
        f = packets.decode_bytes(ui("521S80", "N0CALL", info))
        a = f["aprs"]
        self.assertEqual(a["mic_e_message"], "Emergency")
        self.assertTrue(a["emergency"])
        self.assertTrue(f["emergency"])
        self.assertAlmostEqual(a["lat"], 52.23, places=3)
        self.assertAlmostEqual(a["lon"], 21.01, places=3)
        self.assertTrue(scan_frame(f)["flag"])
        self.assertIn("aprs-emergency", scan_frame(f)["terms"])

    def test_mic_e_altitude_after_radio_type(self):
        info = b'`(_f   >/]"4T}hello='
        a = packets.decode_bytes(ui("S32U6T", "N0CALL", info))["aprs"]
        self.assertEqual((a["alt_m"], a["comment"]), (61, "hello"))

    def test_message_reply_ack(self):
        a = packets.parse_aprs(":N0CALL   :hi{AB}CD")
        self.assertEqual((a["message"], a["msgno"]), ("hi", "AB"))

    def test_corrupted_info_never_raises(self):
        # 0xb2/0xb9 are Latin-1 superscripts: str.isdigit() is true for them, int() raises.
        self.assertEqual(packets.parse_aprs("!4\xb203.50N/07201.75W-x")["error"], "undecodable")
        rnd = random.Random(1)
        seeds = [b"!4903.50N/07201.75W-Test /A=001234", b"=/5L!!<*e7>7P[", b"@092345z4903.50N/07201.75W>088/036",
                 b'`(_fn"Oj/]"4T}x', b";LEADER   *092345z4903.50N/07201.75W>", b")AID #2!4903.50N/07201.75WA",
                 b":N0CALL   :hi{003", b"T#005,199,000,255,073,123,01101001", b">092345zNet"]
        for _ in range(20000):
            info = bytearray(rnd.choice(seeds))
            for _ in range(rnd.randint(1, 3)):
                info[rnd.randrange(len(info))] = rnd.choice([0xB2, 0xB9, rnd.randrange(256)])
            packets.decode_bytes(ui("S32U6T", "N0CALL", bytes(info)))

    def test_emergency_word_in_status(self):
        f = packets.decode_bytes(ui("APRS", "N0CALL", b">EMERGENCY need assistance"))
        self.assertTrue(f["aprs"]["emergency"])
        self.assertTrue(scan_frame(f)["flag"])

    def test_ordinary_status_not_emergency(self):
        for info in (b">Emergency net Sunday 20:00", b">EMERGENCY NET tonight", b">73 from orbit"):
            f = packets.decode_bytes(ui("APRS", "N0CALL", info))
            self.assertFalse(f["aprs"]["emergency"], info)
            self.assertFalse(scan_frame(f)["flag"], info)


class TestCLI(unittest.TestCase):
    def test_cli_prints_contract(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "frame"
            p.write_bytes(bytes.fromhex(ISS_HEX))
            out = subprocess.run([sys.executable, "-m", "comms.packets", str(p)], cwd=ROOT,
                                 capture_output=True, text=True, check=True).stdout
        res = json.loads(out)
        fr = res["frames"][0]
        for k in ("src", "dst", "via", "text", "kind"):
            self.assertIn(k, fr)
        self.assertEqual(fr["kind"], "aprs")


@unittest.skipUnless(FRAMES.is_dir() and any(FRAMES.iterdir()), "no downloaded frames in data/frames")
class TestDownloadedFrames(unittest.TestCase):
    def test_all_cached_frames(self):
        res = packets.parse_files(sorted(FRAMES.iterdir()))
        kinds = {}
        for f in res["frames"]:
            kinds[f["kind"]] = kinds.get(f["kind"], 0) + 1
            if "_25544_" in f["file"]:
                self.assertEqual((f["kind"], f["src"]), ("aprs", "RS0ISS"), f["file"])
            if f["file"].startswith("CW_"):
                self.assertEqual(f["kind"], "raw", f["file"])
                self.assertTrue(f["text"], f["file"])
            if f["file"].startswith("FM_61781"):
                self.assertEqual(f["kind"], "raw")
        print(f"\n  {len(res['frames'])} cached frames: {kinds}", file=sys.stderr)
        self.assertGreater(kinds.get("aprs", 0), 0)


if __name__ == "__main__":
    unittest.main()
