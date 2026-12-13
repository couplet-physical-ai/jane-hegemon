"""tasks/kit/contact_tally.pair_tally: THE one tally of a full contact report (jh-l12-delivered2): sums and moments per
header, every point and anchor once (overlapping ranges, a contact repeated in another header of the same actor
pair), the anchor miss and the anchorless pair. Stdlib only."""
from __future__ import annotations

import types
import unittest

from tasks.kit.contact_tally import pair_tally


def hdr(a0, a1, off, n, foff=0, fn=0, c0=0, c1=0):
    return types.SimpleNamespace(actor0=a0, actor1=a1, collider0=c0, collider1=c1, contact_data_offset=off,
                                 num_contact_data=n, friction_anchors_offset=foff, num_friction_anchors_data=fn)


def pt(J, x=(0.0, 0.0, 0.0)):
    return types.SimpleNamespace(impulse=J, position=x)


class Tally(unittest.TestCase):
    def test_sums_moments_and_anchors(self):
        heads = [hdr(1, 2, 0, 2, 0, 1)]
        data = [pt((0, 0, 1.0), (0.01, 0, 0)), pt((0, 0, 1.0), (-0.01, 0, 0))]
        anchors = [pt((0.5, 0, 0), (0, 0.02, 0))]
        (hd, J, xJ, info), = pair_tally(heads, data, anchors)
        self.assertEqual(J, (0.5, 0.0, 2.0))
        self.assertAlmostEqual(xJ[0], 0.0)
        self.assertAlmostEqual(xJ[2], -0.01)            # (0, 0.02, 0) x (0.5, 0, 0) = (0, 0, -0.01)
        self.assertEqual((info["pts"], info["anc"], info["dup"], info["miss"], info["anchorless"]), (2, 1, 0, False, False))

    def test_overlapping_ranges_count_once(self):
        """Two headers pointing at the same contact data: the impulses are summed once."""
        data = [pt((0, 0, 1.0), (0, 0, 0)), pt((0, 0, 1.0), (0.01, 0, 0))]
        res = pair_tally([hdr(1, 2, 0, 2, c0=5, c1=6), hdr(1, 2, 0, 2, c0=5, c1=7)], data, [])
        self.assertEqual(sum(r[1][2] for r in res), 2.0)
        self.assertEqual(res[1][3]["dup"], 2)

    def test_a_contact_repeated_in_another_header_of_the_pair_counts_once(self):
        """The full point list of an actor pair repeated under each of its N shape-pair headers (N copies): 1 x, not N x."""
        pts = [pt((0, 0, 0.25), (0.01 * i, 0.0, 0.0)) for i in range(4)]
        data = pts * 5
        heads = [hdr(1, 2, 4 * k, 4, c0=10 + k, c1=20 + k) for k in range(5)]
        res = pair_tally(heads, data, [])
        self.assertAlmostEqual(sum(r[1][2] for r in res), 1.0)
        self.assertEqual(sum(r[3]["dup"] for r in res), 16)

    def test_equal_numbers_on_other_actor_pairs_all_count(self):
        """Two bodies with identical contacts (mirror cases): different actor pairs are never merged."""
        data = [pt((0, 0, 1.0), (0, 0, 0)), pt((0, 0, 1.0), (0, 0, 0))]
        res = pair_tally([hdr(1, 2, 0, 1), hdr(3, 4, 1, 1)], data, [])
        self.assertEqual([r[1][2] for r in res], [1.0, 1.0])

    def test_points_within_one_header_are_its_own(self):
        data = [pt((0, 0, 0.25))] * 4
        (_, J, _, info), = pair_tally([hdr(7, 99, 0, 4)], data, [])
        self.assertEqual(J[2], 1.0)
        self.assertEqual(info["dup"], 0)

    def test_miss_and_anchorless(self):
        data = [pt((0, 0, 1.0))]
        r_miss, = pair_tally([hdr(1, 2, 0, 1, 0, 2)], data, [])          # anchors announced, buffer empty
        self.assertTrue(r_miss[3]["miss"])
        self.assertEqual(r_miss[1], (0.0, 0.0, 1.0))
        r_none, = pair_tally([hdr(1, 2, 0, 1)], data, [])                # loaded, no anchor announced
        self.assertTrue(r_none[3]["anchorless"])
        r_idle, = pair_tally([hdr(1, 2, 0, 1)], [pt((0, 0, 0.0))], [])  # an unloaded point needs no friction
        self.assertFalse(r_idle[3]["anchorless"])

    def test_want_filters_before_any_work(self):
        res = pair_tally([hdr(1, 2, 0, 1), hdr(3, 4, 1, 1)], [pt((0, 0, 1.0)), pt((0, 0, 2.0))], [],
                         want=lambda hd: hd.actor0 == 3)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0][1], (0.0, 0.0, 2.0))


if __name__ == "__main__":
    unittest.main()
