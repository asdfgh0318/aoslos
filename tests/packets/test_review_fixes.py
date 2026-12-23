"""Cases found in review on 23 Dec 2026."""
import time, unittest
from comms.callsigns import extract
from comms.distress import scan


class ReviewFixes(unittest.TestCase):
    def test_sos_run_together_or_letter_by_letter(self):
        for t in ("SOSSOS DE N0CALL", "SOSSOSSOS", "S O S", "SOSSOSSO"):
            self.assertTrue(scan(t, "morse")["flag"], t)
        for t in ("SOSA DE N0CALL", "ASOS", "DE SO5SOS K"):
            self.assertFalse(scan(t, "morse")["flag"], t)

    def test_web_address_is_not_a_callsign(self):
        self.assertEqual(extract("UT1WWW.SPACE.T.U-TOKYO.AC.JP de JR5YGJ"), ["JR5YGJ"])

    def test_long_runs_of_digit_words_are_fast(self):
        t = time.time(); extract("one " * 3000)
        self.assertLess(time.time() - t, 2)
