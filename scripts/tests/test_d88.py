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

    def test_a_later_lineages_task_waits_for_its_boundary(self):
        """D88 addendum (Nov 21): from lineage 7, a ready task authored for a later lineage never joins (it stays in the
        pool for its own boundary); before lineage 7 the join is unchanged."""
        import json
        import types
        tasks = {"T533": {"pool": "ready", "authored_for": 8}, "T536": {"pool": "ready", "authored_for": 7},
                 "T510": {"pool": "ready"}}
        d = L.Driver.__new__(L.Driver)
        d.w = types.SimpleNamespace(git=lambda *a, **k: types.SimpleNamespace(
            returncode=0, stdout=" ".join(f"tasks/{t}" for t in tasks)))
        d.scratch_repo = lambda: Path("/nonexistent")
        d.show_main = lambda path: (json.dumps({**tasks[path.split("/")[1]], "id": path.split("/")[1]})
                                    if path.startswith("tasks/T") else "{}")
        spec = {"conditions": ["nominal"], "profiles": ["reg"]}
        orig_spec, orig_d83 = L._task_spec, L.d83_admits
        L._task_spec, L.d83_admits = (lambda tj: spec), (lambda tj, led: (True, ""))
        try:
            self.assertEqual(sorted(d.ready_pool(7, {})), ["T510", "T536"])
            self.assertEqual(d.pool_later, {"T533": 8})
            self.assertEqual(sorted(d.ready_pool(8, {})), ["T510", "T533", "T536"])
            self.assertEqual(sorted(d.ready_pool(6, {})), ["T510", "T533", "T536"])   # before D88: unchanged
        finally:
            L._task_spec, L.d83_admits = orig_spec, orig_d83

    def test_constants_fixed(self):
        self.assertEqual((L.D88_CAP, L.D88_PER_ROOM, L.D88_SEED, L.D88_FROM_LINEAGE),
                         (20, 4, "D88-de7464b868c297d1", 7))


if __name__ == "__main__":
    unittest.main()
