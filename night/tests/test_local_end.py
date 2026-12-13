"""D73: the night's end time in the night's own zone (exam night.local_end), else UTC as before."""
import datetime as dt
import unittest

from night import run as R

T = dt.datetime(2026, 11, 19, 21, 28, tzinfo=dt.timezone.utc)


class LocalEnd(unittest.TestCase):
    def test_without_key_utc_unchanged(self):
        self.assertEqual(R.night_end_text(T, None), "21:28")
        self.assertEqual(R.night_end_text(T, {"tz": "America/New_York"}), "21:28")   # lineage 3: as before

    def test_with_key_night_zone(self):
        self.assertEqual(R.night_end_text(T, {"tz": "America/New_York", "local_end": True}), "16:28")

    def test_rule_validation(self):
        base = {"rerun_discordant": 2, "ship_floor": 2, "hard_cap": True, "tz": "America/New_York"}
        self.assertEqual(R.night_rule({**base, "local_end": True})["local_end"], True)
        self.assertNotIn("local_end", R.night_rule(base))
        with self.assertRaises(ValueError):
            R.night_rule({**base, "local_end": False})
        with self.assertRaises(ValueError):
            R.night_rule({"rerun_discordant": 2, "ship_floor": 2, "local_end": True})   # no tz


if __name__ == "__main__":
    unittest.main()
