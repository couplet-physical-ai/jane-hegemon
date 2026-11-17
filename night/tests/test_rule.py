"""The night's ship rule per lineage (D29): lineage 2 (no `night` exam key) byte for byte as before; lineage 3+
(`night: {rerun_discordant, ship_floor}`) re-runs the discordant orders on both libraries and ships above a floor."""
import json
import unittest

from night.tests import l2_golden as G


class Lineage2Unchanged(unittest.TestCase):
    """Goldens written by the code before the lineage-3 rule (04966b7): the recorded lineage-2 rehearsal (84 orders,
    5 W / 2 L) and two whole fake nights give the same answer text, events, rehearsal files, README and ship decision."""

    @classmethod
    def setUpClass(cls):
        cls.golden = json.loads(G.GOLDEN.read_text())

    def test_recorded_rehearsal(self):
        got = json.loads(json.dumps(G.recorded_rehearsal()))
        want = self.golden["recorded"]
        for k in want:
            self.assertEqual(got[k], want[k], k)
        self.assertEqual(got["ship"]["0"][:2], [True, "ok"])

    def test_fake_nights(self):
        for mode in ("ship", "lose"):
            got = G.fake_night(mode)
            got.pop("res")
            got = json.loads(json.dumps(got))
            want = self.golden[f"fake_night_{mode}"]
            for k in want:
                self.assertEqual(got[k], want[k], f"{mode}: {k}")


if __name__ == "__main__":
    unittest.main()
