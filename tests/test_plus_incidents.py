import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "collector"))

from plus_incidents import parse_plus_page  # noqa: E402


class PlusIncidentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corridor = json.loads((ROOT / "corridor.json").read_text(encoding="utf-8"))
        html = (ROOT / "tests" / "fixtures" / "plus_page.html").read_text(encoding="utf-8")
        cls.incidents = parse_plus_page(html, cls.corridor)

    def test_parses_public_cards(self):
        self.assertGreaterEqual(len(self.incidents), 5)

    def test_maps_seremban_accident_onto_corridor(self):
        hit = next(i for i in self.incidents if i.get("kmFrom") == 265.7)
        self.assertTrue(hit["onCorridor"])
        self.assertEqual(hit["direction"], "southbound")
        self.assertEqual(hit["type"], "accident")
        self.assertEqual(hit["flow"], "heavy")
        self.assertTrue(any("seremban" in sid or "port_dickson" in sid for sid in hit["segmentIds"]))

    def test_ignores_northern_km_that_overlaps_this_corridor(self):
        text = (
            "8:50hrs Pengaktifan Smartlane Km 221.2 - Km 213.6 arah Utara "
            "dari Changkat Jering ke Taiping (U). Lorong kecemasan boleh dilalui."
        )
        from plus_incidents import map_incident_to_segments, parse_incident

        mapped = map_incident_to_segments(parse_incident(text), self.corridor)
        self.assertFalse(mapped["onCorridor"])

    def test_ignores_off_corridor_ipoh(self):
        hit = next(i for i in self.incidents if i.get("kmFrom") == 301.0)
        self.assertFalse(hit["onCorridor"])
        self.assertEqual(hit["segmentIds"], [])

    def test_cleared_incident_marked_selesai(self):
        hit = next(i for i in self.incidents if i.get("kmFrom") == 80.2)
        self.assertTrue(hit["cleared"])
        self.assertEqual(hit["flow"], "clear")
        self.assertTrue(hit["onCorridor"])

    def test_ayer_keroh_km_maps_to_nearby_segment(self):
        hit = next(i for i in self.incidents if i.get("kmFrom") == 193.2)
        self.assertTrue(hit["onCorridor"])
        joined = " ".join(hit["segmentIds"])
        self.assertIn("ayer_keroh", joined)


if __name__ == "__main__":
    unittest.main()
