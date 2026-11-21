"""D88 (overseer, Nov 21): lineage 7+ joins at most 20 first-time tasks; over the cap a room-balanced subset (<= 4 per
room, round-robin, seeded ties)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lineages as L  # noqa: E402


class D88(unittest.TestCase):
    def test_room_key(self):
        self.assertEqual(L.d88_room({"setting": "Records store, wire sorting rack: the robot"}), "records store")
        self.assertEqual(L.d88_room({"setting": "Loading dock: an outbound pallet"}), "loading dock")
        self.assertEqual(L.d88_room({"room": "Bakery", "setting": "x, y"}), "bakery")
        self.assertEqual(L.d88_room({}), "?")

    def test_under_the_cap_all_join(self):
        rooms = {f"T{500 + i}": "a" for i in range(3)}
        self.assertEqual(L.d88_select(rooms, {}, 20), (sorted(rooms), []))

    def test_per_room_cap_and_balance(self):
        rooms = {**{f"T{600 + i}": "big" for i in range(9)}, **{f"T{700 + i}": f"r{i}" for i in range(6)},
                 **{f"T{800 + i}": "two" for i in range(2)}}
        joined, deferred = L.d88_select(rooms, {}, 12)
        self.assertEqual(len(joined), 12)
        self.assertEqual(sum(rooms[t] == "big" for t in joined), 4)    # capped at 4
        self.assertEqual(sum(rooms[t] == "two" for t in joined), 2)
        self.assertEqual(sorted(joined + deferred), sorted(rooms))
        self.assertEqual(L.d88_select(rooms, {}, 12), (joined, deferred))   # the seed fixes it

    def test_round_robin_spreads_before_filling(self):
        rooms = {**{f"T{600 + i}": "a" for i in range(4)}, **{f"T{700 + i}": "b" for i in range(4)},
                 **{f"T{800 + i}": "c" for i in range(4)}}
        joined, _ = L.d88_select(rooms, {}, 6)
        self.assertEqual(sorted(sum(rooms[t] == r for t in joined) for r in "abc"), [2, 2, 2])

    def test_constants_fixed(self):
        self.assertEqual((L.D88_CAP, L.D88_PER_ROOM, L.D88_SEED, L.D88_FROM_LINEAGE),
                         (20, 4, "D88-de7464b868c297d1", 7))


if __name__ == "__main__":
    unittest.main()
