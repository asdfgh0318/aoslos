"""Tests for comms.distress, both ways: calls for help must flag, ordinary talk must not.
Run: python3 -m unittest discover -s tests/packets -v (from the repo root).
The phrases are written for this test; nothing here was or should be transmitted.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from comms.distress import scan, scan_frame  # noqa: E402

POSITIVE = {
    # text: (kind, expected term)
    "Mayday mayday mayday, this is yacht Example": ("voice", "mayday"),
    "MAYDAY": ("voice", "mayday"),
    "pan-pan pan-pan pan-pan, engine failure": ("voice", "pan-pan"),
    "Pan Pan, all stations": ("voice", "pan-pan"),
    "SOS SOS SOS": ("voice", "sos"),
    "S.O.S.": ("voice", "sos"),
    "sos sos": ("voice", "sos"),
    "we have an emergency on board": ("voice", "emergency"),
    "please help, we are lost": ("voice", "help"),
    "help help": ("voice", "help"),
    "Help!": ("voice", "help"),
    "we need help, two people injured": ("voice", "help"),
    "send help to the north ridge": ("voice", "help"),
    "help me, I can't move": ("voice", "help"),
    "vessel in distress": ("voice", "distress"),
    # No punctuation, with a negation about something else (speech models write this)
    "we have no engine mayday mayday": ("voice", "mayday"),
    "I can not swim help me": ("voice", "help"),
    "no power SOS SOS": ("voice", "sos"),
    "we have no water send help": ("voice", "help"),
    "nie mam silnika ratunku": ("voice", "ratunku"),
    "nie ma sygnału mayday": ("voice", "mayday"),
    "не могу идти помогите": ("voice", "pomogite"),
    "no puedo moverme socorro": ("voice", "socorro"),
    "pan, pan, pan, all stations": ("voice", "pan-pan"),
    "need help with an injured man": ("voice", "help"),
    "there is no road out we need medical help": ("voice", "help"),
    "we are in an emergency": ("voice", "emergency"),
    "call emergency services": ("voice", "emergency"),
    # Polish
    "Pomocy! Jestem w górach": ("voice", "pomocy"),
    "ratunku, ratunku": ("voice", "ratunku"),
    "potrzebuję pomocy, jestem ranny": ("voice", "potrzebuje pomocy"),
    "wzywam pomocy": ("voice", "potrzebuje pomocy"),
    "na pomoc!": ("voice", "na pomoc"),
    # Spanish
    "¡Socorro! socorro": ("voice", "socorro"),
    "auxilio, auxilio": ("voice", "auxilio"),
    "necesitamos ayuda urgente": ("voice", "ayuda"),
    "ayúdenme por favor": ("voice", "ayuda"),
    "tenemos una emergencia": ("voice", "emergencia"),
    # German
    "Hilfe! Hilfe!": ("voice", "hilfe"),
    "wir brauchen Hilfe": ("voice", "hilfe"),
    "das ist ein Notfall": ("voice", "notfall"),
    "Schiff in Seenot": ("voice", "seenot"),
    "Hilfe, wir sind verletzt!": ("voice", "hilfe"),
    # French
    "au secours !": ("voice", "au secours"),
    "à l'aide, à l'aide": ("voice", "a l'aide"),
    "aidez-moi": ("voice", "aidez-moi"),
    "c'est une urgence": ("voice", "urgence"),
    "navire en détresse": ("voice", "detresse"),
    # Russian
    "Помогите!": ("voice", "pomogite"),
    "спасите нас": ("voice", "spasite"),
    "нам нужна помощь": ("voice", "nuzhna pomoshch"),
    "на помощь": ("voice", "na pomoshch"),
    "терпим бедствие": ("voice", "bedstvie"),
    "мэйдэй мэйдэй": ("voice", "mayday"),
    # Italian, Portuguese
    "aiuto aiuto": ("voice", "aiuto"),
    "preciso de ajuda": ("voice", "ajuda"),
    # Morse
    "SOS SOS DE N0CALL": ("morse", "sos"),
    "...---...": ("morse", "sos"),
    "CQ SOS K": ("morse", "sos"),
    "HELP": ("morse", "help"),
    "MAYDAY MAYDAY": ("morse", "mayday"),
    # Packet text
    "message to N0CALL: HELP ME, stuck on the ridge": ("packet", "help"),
    "status: SOS": ("packet", "sos"),
}

NEGATIVE = [
    # (text, kind)
    ("this is not an emergency", "voice"),
    ("no emergency, just testing the repeater", "voice"),
    ("thanks for the help, 73", "voice"),
    ("can you help me with the antenna", "voice"),
    ("I need help with my antenna setup", "voice"),
    ("the helpful operator helped a lot", "voice"),
    ("emergency net tonight on two metres", "voice"),
    ("in case of emergency call 112", "voice"),
    ("vos sos un genio, che", "voice"),          # Spanish: "you are a genius"
    ("sos de Buenos Aires?", "voice"),
    ("we drove through Socorro, New Mexico", "voice"),
    ("Sosnowiec, Polska", "voice"),
    ("nie potrzebuję pomocy, dziękuję", "voice"),
    ("aidez-nous à trouver la fréquence", "voice"),
    ("на помощь пришёл сосед", "voice"),
    ("zestaw pierwszej pomocy", "voice"),
    ("przy pomocy anteny yagi", "voice"),
    ("dziękuję za pomoc", "voice"),
    ("es ist kein Notfall", "voice"),
    ("mit Hilfe des Empfängers", "voice"),
    ("danke für die Hilfe", "voice"),
    ("à l'aide d'un récepteur SDR", "voice"),
    ("ce n'est pas une urgence", "voice"),
    ("numéro d'urgence", "voice"),
    ("no necesito ayuda, gracias", "voice"),
    ("en caso de emergencia", "voice"),
    ("primeros auxilios", "voice"),
    ("нам не нужна помощь", "voice"),
    ("this is not a mayday", "voice"),
    ("we do not need help", "voice"),
    ("nobody needs help here", "voice"),
    ("not in distress", "voice"),
    ("we don't have an emergency", "voice"),
    ("no es una emergencia", "voice"),
    ("no hay ninguna emergencia", "voice"),
    ("TNX FER HELP 73", "morse"),
    ("kein echter Notfall", "voice"),
    ("potrzebuję pomocy z anteną", "voice"),
    ("panorama, pan and tilt", "voice"),
    ("may day parade", "voice"),
    ("good morning, five by nine, 73", "voice"),
    # Morse: SOS only as a whole token
    ("CQ DE DL1SOS K", "morse"),
    ("SOSNOWIEC", "morse"),
    ("A EHIS IS EKS#1 1 HELL THIS IS K AS#", "morse"),   # real noisy CW decode: HELL is not HELP
    ("E EE E E H S H S S S BH YJ0W", "morse"),           # real noisy CW decode: S S S is not SOS
    ("DP0AIS DP0AIS 0DBM", "morse"),
    # Packet text
    ("status: 6C Bravo Satelit Indonesia", "packet"),
    ("Mic-E position 0.0055N 0.1667E; message: Special; ARISS-International Space Station", "packet"),
    ("message to N0CALL: 73 from orbit", "packet"),
    ("telemetry #027: 144, 198, 253, 000, 000 bits 00000010", "packet"),
    ("", "voice"),
]


class TestDistress(unittest.TestCase):
    def test_positive(self):
        for text, (kind, term) in POSITIVE.items():
            r = scan(text, kind)
            self.assertTrue(r["flag"], f"{text!r} ({kind}) should flag: {r}")
            self.assertIn(term, r["terms"], f"{text!r}: {r['terms']}")

    def test_negative(self):
        for text, kind in NEGATIVE:
            r = scan(text, kind)
            self.assertFalse(r["flag"], f"{text!r} ({kind}) should not flag: {r}")

    def test_suppressed_are_reported(self):
        r = scan("this is not an emergency", "voice")
        self.assertEqual(r["suppressed"][0]["reason"], "negated")

    def test_exercise_qualifier_keeps_flag(self):
        r = scan("exercise exercise exercise, mayday", "voice")
        self.assertTrue(r["flag"])
        self.assertIn("exercise", r["qualifiers"])

    def test_match_positions(self):
        text = "73, Pomocy!"
        m = scan(text)["matches"][0]
        self.assertEqual(text[m["start"]:m["end"]], "Pomocy")

    def test_languages_covered(self):
        langs = set()
        for text, (kind, _) in POSITIVE.items():
            langs.update(m["lang"] for m in scan(text, kind)["matches"])
        for lang in ("en", "pl", "es", "de", "fr", "ru", "intl"):
            self.assertIn(lang, langs)

    def test_scan_frame_aprs(self):
        self.assertTrue(scan_frame({"text": "Mic-E position ...; message: Emergency",
                                    "aprs": {"emergency": True, "mic_e_message": "Emergency"}})["flag"])
        self.assertFalse(scan_frame({"text": "status: on the air", "aprs": {"emergency": False}})["flag"])

    def test_rates(self):
        tp = sum(scan(t, k)["flag"] for t, (k, _) in POSITIVE.items())
        fp = sum(scan(t, k)["flag"] for t, k in NEGATIVE)
        print(f"\n  distress: {tp}/{len(POSITIVE)} positives flagged, {fp}/{len(NEGATIVE)} negatives flagged",
              file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
