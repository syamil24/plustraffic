import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "collector"))

from collect import _corridor_land_weather  # noqa: E402


class WeatherFilterTests(unittest.TestCase):
    def test_ignores_marine_warning_that_mentions_east_johor_waters(self):
        text = (
            "Strong Winds and Rough Seas Warning. Thunderstorms over the waters of "
            "East Johor and Southern Straits Of Melaka."
        )
        self.assertFalse(_corridor_land_weather(text))

    def test_keeps_land_thunderstorm_warning_for_johor_districts(self):
        text = (
            "Thunderstorms Warning. Thunderstorms and heavy rain are expected over "
            "the states of Johor (Kulai, Johor Bahru) and Melaka (Alor Gajah)."
        )
        self.assertTrue(_corridor_land_weather(text))

    def test_keeps_negeri_sembilan_rain_warning(self):
        text = "Continuous rain warning for Negeri Sembilan and Melaka."
        self.assertTrue(_corridor_land_weather(text))


if __name__ == "__main__":
    unittest.main()
