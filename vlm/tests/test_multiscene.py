"""The look skill's multi-scene source (D68): the key and config schema, the examples from a pinned set, the room cap,
the leave-room-out holdback and the manifest's multi-scene cells."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from vlm import data as D
from vlm import key as K
from vlm import manifest as M
from ci import withheld as WH

L4 = WH.exam(4)
L4_REAL = WH.derive(lambda L4: json.loads(json.dumps(L4)), L4)
if not isinstance(L4, WH.Withheld):
    (L4["vlm"].get("data") or {}).pop("multiscene_set", None)   # the "without the pin" baseline (lineage 4 pins it since Nov 19)


def key_with(sha: str) -> dict:
    k = K.check_key(L4["vlm"])
    k["data"] = dict(k["data"], multiscene_set=sha)
    return k


class Schema(unittest.TestCase):
    def test_default_is_unchanged(self):
        k = K.check_key(L4["vlm"])
        self.assertEqual(k["data"]["multiscene_set"], "")
        cfg = K.check_config({}, k)
        self.assertNotIn("multiscene", cfg["data"]["sources"])
        self.assertEqual(cfg["data"]["max_scene_share"], 0.5)

    def test_multiscene_needs_the_exam_set(self):
        k = K.check_key(L4["vlm"])
        with self.assertRaises(ValueError):
            K.check_config({"data": {"sources": {"gt": 1.0, "multiscene": 1.0}}}, k)
        K.check_config({"data": {"sources": {"gt": 1.0, "multiscene": 1.0}}}, key_with("e" * 64))
        with self.assertRaises(ValueError):
            K.check_config({"data": {"max_scene_share": 0.6}}, k)
        with self.assertRaises(ValueError):
            K.check_key({**L4["vlm"], "data": {**(L4["vlm"].get("data") or {}), "multiscene_set": "zz"}})


def ex(i: int, q: str, source: str, cell: str, task: str, scene: str | None, seed: int) -> dict:
    meta = {"task": task, "condition": "nominal" if task == "P4a" else f"{task}:nominal", "profile": "reg"}
    if scene:
        meta["scene"] = scene
    return {"id": f"{i:016x}", "q": q, "choices": K.QUESTIONS[q]["choices"],
            "target": {c: float(j == 0) for j, c in enumerate(K.QUESTIONS[q]["choices"])}, "source": source,
            "cell": cell, "_scenario": f"{task}/nominal/reg", "_seed": seed, "meta": meta, "_frames": {}}


class Select(unittest.TestCase):
    def test_room_cap_and_leave_room_out(self):
        exs, i = [], 0
        for c in range(60):                       # the lineages' P4a cells: one room
            for _ in range(5):
                i += 1
                exs.append(ex(i, "hand", "gt", f"lineage-3/shared/day-1/c{c}", "P4a", None, 940100 + c))
        rooms = {"T401": "workshop", "T405": "kitchen", "T406": "lab bench"}
        for t, room in rooms.items():
            for c in range(8):
                for _ in range(5):
                    i += 1
                    exs.append(ex(i, "hand", "multiscene", f"ms/{t}/nominal/s{880000 + c}", t, room, 880000 + c))
        cfg = K.check_config({"data": {"sources": {"gt": 1.0, "multiscene": 1.0}, "rebalance": "none",
                                       "max_per_cell": 100}}, key_with("e" * 64))
        sel = D.select(cfg, key_with("e" * 64), L4, exs, ms_holdout_scenes=["kitchen"])
        rooms_train = Counter(D.scene_of(e) for e in sel["train"])
        self.assertLessEqual(max(rooms_train.values()) / sum(rooms_train.values()), 0.5)
        self.assertNotIn("kitchen", rooms_train)
        self.assertEqual({D.scene_of(e) for e in sel["holdback"] if e["source"] == "multiscene"}, {"kitchen"})
        self.assertGreater(sel["dropped"].get("max_scene_share", 0), 0)
        # a small per-question cap keeps every room's share; held-back rooms are capped per room, the same rows each time
        cfg2 = K.check_config({"data": {"sources": {"gt": 1.0, "multiscene": 1.0}, "rebalance": "none",
                                        "max_per_cell": 100, "max_per_question": 40}}, key_with("e" * 64))
        s2 = D.select(cfg2, key_with("e" * 64), L4, exs, ms_holdout_scenes=["kitchen"], ms_hold_per_room=7)
        r2 = Counter(D.scene_of(e) for e in s2["train"])
        self.assertEqual(sum(r2.values()), 40)
        self.assertLessEqual(max(r2.values()), 20)
        held = [e for e in s2["holdback"] if e["source"] == "multiscene"]
        self.assertEqual(len(held), 7)
        s3 = D.select(cfg2, key_with("e" * 64), L4, exs, ms_holdout_scenes=["kitchen"], ms_hold_per_room=7)
        self.assertEqual([e["id"] for e in s3["holdback"]], [e["id"] for e in s2["holdback"]])
        # without multi-scene examples the selection is what it was (no room cap)
        p4a = [e for e in exs if e["source"] == "gt"]
        cfg0 = K.check_config({"data": {"rebalance": "none", "max_per_cell": 100}}, K.check_key(L4["vlm"]))
        s0 = D.select(cfg0, K.check_key(L4["vlm"]), L4, p4a)
        self.assertNotIn("max_scene_share", s0["dropped"])


class SourceMix(unittest.TestCase):
    def test_a_halved_room_keeps_its_ground_truth(self):
        exs, i = [], 0
        for src, n in (("jev", 10), ("teacher", 50), ("gt", 40)):
            for _ in range(n):
                i += 1
                exs.append(ex(i, "hand", src, f"lineage-3/shared/day-1/c{i}", "P4a", None, 940100 + i))
        for c in range(100):
            i += 1
            exs.append(ex(i, "hand", "multiscene", f"ms/T401/nominal/s{880000 + c}", "T401", "workshop", 880000 + c))
        cfg = K.check_config({"data": {"sources": {"jev": 1.0, "teacher": 1.0, "gt": 0.5, "multiscene": 0.5},
                                       "rebalance": "none", "max_per_question": 100}}, key_with("e" * 64))
        key = dict(key_with("e" * 64), data={**key_with("e" * 64)["data"], "holdback_mod": 10 ** 6})
        sel = D.select(cfg, key, L4, exs)
        lab = Counter(e["source"] for e in sel["train"] if D.scene_of(e) == "lab bench")
        self.assertEqual(sum(lab.values()), 50)
        self.assertEqual(lab, Counter({"teacher": 25, "gt": 20, "jev": 5}))


class FromSet(unittest.TestCase):
    def setUp(self):
        from data.multiscene import build as MB
        from data.multiscene.tests.fixture import make_set
        self.tmp = Path(tempfile.mkdtemp())
        self.set_dir, self.sha = make_set(self.tmp)
        self._root = MB.ROOT
        MB.ROOT = self.tmp

    def tearDown(self):
        from data.multiscene import build as MB
        MB.ROOT = self._root
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_examples_and_manifest_cells(self):
        k = key_with(self.sha)
        exs, cells, info = D.multiscene_examples(k, L4)
        self.assertEqual(info["rows"], 24)
        self.assertEqual({e["q"] for e in exs}, {"hand", "where", "placed"})
        self.assertTrue(all(e["source"] == "multiscene" and M.MS_CELL.match(e["cell"]) for e in exs))
        for name, rec in cells.items():
            self.assertIsNone(M._cell_problem(name, rec, L4), name)
        bad = dict(next(iter(cells.values())), seed=960016)
        self.assertIsNotNone(M._cell_problem(next(iter(cells)), bad, L4))
        self.assertEqual(D.multiscene_examples(K.check_key(L4["vlm"]), L4), ([], {}, {}))


if __name__ == "__main__":
    unittest.main()
