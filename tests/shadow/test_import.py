# python3 -m unittest tests/shadow/test_import.py
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from import_spoofcheck import drop_land_echoes, merge_split_echoes, metres_inland


def at(cls, metres):
    return {"class": cls, "lat": 55 + metres / 111320, "lng": 12.0}


class SplitEchoes(unittest.TestCase):
    def test_echo_next_to_a_matched_ship_is_merged(self):
        kept, n = merge_split_echoes([at("consistent", 0), at("radar_only", 100), at("radar_only", 900)])
        self.assertEqual((len(kept), n), (2, 1))

    def test_chain_of_echoes_is_one_object(self):
        kept, n = merge_split_echoes([at("radar_only", m) for m in (0, 400, 200, 2000)])
        self.assertEqual((len(kept), n), (2, 2))

    def test_not_seen_ships_do_not_absorb_echoes(self):
        kept, n = merge_split_echoes([at("not_seen", 0), at("radar_only", 10)])
        self.assertEqual((len(kept), n), (2, 0))

    def test_land_side_of_the_coastline(self):
        north = [[(55.0, 11.0), (55.0, 13.0)]]           # drawn eastwards: land on the left, to the north
        self.assertAlmostEqual(metres_inland(at("x", 500), north), 500, delta=1)
        self.assertAlmostEqual(metres_inland(at("x", -500), north), -500, delta=1)

    def test_echoes_on_land_and_at_the_shore_are_left_out(self):
        north = [[(55.0, 11.0), (55.0, 13.0)]]
        t = [at("radar_only", 300), at("radar_only", -50), at("radar_only", -900), at("consistent", 50), at("consistent", 400), at("not_seen", 900)]
        kept, n = drop_land_echoes(t, north)
        self.assertEqual(([k["class"] for k in kept], n), (["radar_only", "consistent", "not_seen"], 3))
        self.assertEqual(drop_land_echoes(t, [])[1], 0)


if __name__ == "__main__":
    unittest.main()
