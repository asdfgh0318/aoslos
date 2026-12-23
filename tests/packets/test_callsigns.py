"""Tests for comms.callsigns. Run: python3 -m unittest discover -s tests/packets -v (from the repo root).

Callsigns in these tests are format examples (N0CALL-style placeholders, W1AW the ARRL club
station, satellite callsigns). None is looked up.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from comms.callsigns import extract, extract_detailed, is_callsign  # noqa: E402


class TestWritten(unittest.TestCase):
    def test_formats(self):
        cases = {
            "CQ CQ de SP5XYZ k": ["SP5XYZ"],
            "W1AW K1A G4ABC M0ABC 2E0ABC VK2XYZ JA1ABC HB9XYZ 9A1AA 4X1AB": [
                "W1AW", "K1A", "G4ABC", "M0ABC", "2E0ABC", "VK2XYZ", "JA1ABC", "HB9XYZ", "9A1AA", "4X1AB"],
            "DL/SP5XYZ/P and SP5XYZ/M": ["SP5XYZ"],
            "RS0ISS>APRS,ARISS: YB0X-1 via DP0SNX*": ["RS0ISS", "YB0X", "DP0SNX"],
            "de dp0ais dp0ais": ["DP0AIS"],
        }
        for text, want in cases.items():
            self.assertEqual(extract(text), want, text)

    def test_ssid_kept_on_request(self):
        self.assertEqual(extract("YB0X-1 and RS0ISS-0", with_ssid=True), ["YB0X-1", "RS0ISS"])

    def test_not_callsigns(self):
        for text in [
            "mp3 F16 COVID19 A4 B2B P2P 145.825 MHz",
            "E EAE E5L EE",            # CW decoder noise: E is not a one-letter ITU prefix
            "QRZ Q1ABC",               # Q is not allocated
            "1A1AA 0K1AA",             # 0 and 1 do not start a prefix
            "JO92KF JN01 IO91wm",      # Maidenhead locators
            "T1AB=10;U1BS=8047;f1cd=0",  # telemetry keys
            "CUTE 88 CB AA 95 3C 30 2E 84 4D 33 17 42E5",
            "Sp5Xyz",                  # mixed case is not how callsigns are written
            "SOSNOWIEC 2026",
        ]:
            self.assertEqual(extract(text, spelled=False), [], text)

    def test_is_callsign(self):
        self.assertTrue(is_callsign("sp5xyz"))
        self.assertFalse(is_callsign("SP5XYZ/P"))
        self.assertFalse(is_callsign("SP55"))


class TestSpelled(unittest.TestCase):
    def test_nato(self):
        self.assertEqual(extract("this is sierra papa five x-ray yankee zulu, over"), ["SP5XYZ"])
        self.assertEqual(extract("Sierra Papa 5 X ray Yankee Zulu"), ["SP5XYZ"])
        self.assertEqual(extract("whiskey one alfa whiskey"), ["W1AW"])
        self.assertEqual(extract("delta lima niner alpha bravo charlie"), ["DL9ABC"])

    def test_single_letters_and_digits(self):
        self.assertEqual(extract("S P 5 X Y Z calling CQ"), ["SP5XYZ"])

    def test_two_spelled_calls_in_one_run(self):
        self.assertEqual(extract("mike one alfa bravo golf four alfa bravo charlie"), ["M1AB", "G4ABC"])

    def test_repeated_or_adjacent_short_calls(self):
        self.assertEqual(extract("Whiskey 9 Tango, Whiskey 9 Tango"), ["W9T"])
        self.assertEqual(extract("whiskey nine tango kilo five bravo"), ["W9T", "K5B"])

    def test_written_prefix_spelled_suffix(self):
        self.assertEqual(extract("KE4 alpha lima bravo"), ["KE4ALB"])
        self.assertEqual(extract("this is W5 Alpha Bravo Charlie"), ["W5ABC"])
        self.assertEqual(extract("SP5-XYZ and S-P-5-X-Y-Z"), ["SP5XYZ"])
        self.assertEqual(extract("MP3S mp3-file W3C, 5W at the A4 page"), [])

    def test_polish_digits(self):
        self.assertEqual(extract("sierra papa pięć x-ray yankee zulu"), ["SP5XYZ"])

    def test_leading_word_is_trimmed(self):
        # "i" is a spelled letter too; the run is trimmed until it splits into callsigns.
        self.assertEqual(extract("yes i sierra papa five x-ray yankee zulu"), ["SP5XYZ"])

    def test_spelled_marked(self):
        d = extract_detailed("tu sierra papa five x-ray yankee zulu")
        self.assertTrue(d[0]["spelled"])
        self.assertEqual(d[0]["call"], "SP5XYZ")

    def test_ordinary_speech_has_no_callsigns(self):
        for text in [
            "I'll meet Mike at the hotel one day",
            "we played golf in Lima with Victor and Oscar",
            "one two three four five, testing",
            "a b c",
            "the delta of the river, echo and charlie",
            "hello hello can you hear me, the signal is five by nine",
        ]:
            self.assertEqual(extract(text), [], text)


if __name__ == "__main__":
    unittest.main()
