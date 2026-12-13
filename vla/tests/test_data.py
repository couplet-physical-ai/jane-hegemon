"""vla/data.py: instructions, lineage scan, selection, diversity (D59). Stdlib only (fixture episode files are written
without numpy: just the meta and state headers the devbox side reads)."""
import json
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from vla import data as VD
from vla import key as VK

EXAM = {"task": "P4a", "conditions": ["nominal", "v2:hand_push_target", "v2:surface_slippery"],
        "profiles": ["reg", "hard"], "seed_scheme": {"kind": "per-cell", "stride": 20},
        "seeds": {"train_base": 940100}}
FAMILIES = {"hand_push_target": "hand", "surface_slippery": "physics"}
WO = "Pick up the white ball from the dish, then place the ball in the alumina boat"
KEY = VK.check_key({"encoder": {"name": "e", "sha256": "a" * 64}, "archive": {"manifest_sha256": "b" * 64}})


def npy(descr: str, shape: tuple, data: bytes) -> bytes:
    h = "{'descr': '%s', 'fortran_order': False, 'shape': %s, }" % (descr, repr(shape))
    pad = 64 - (10 + len(h) + 1) % 64
    h = h + " " * pad + "\n"
    return b"\x93NUMPY\x01\x00" + struct.pack("<H", len(h)) + h.encode("latin1") + data


def fake_episode(path: Path, meta: dict, rows: int = 30) -> Path:
    """A minimal floor/vlaio-shaped .npz: meta (uint8 JSON) + state (float32 [rows, 14]) + action."""
    path.parent.mkdir(parents=True, exist_ok=True)
    m = json.dumps({**meta, "format": "jh-vla-episode/1"}, sort_keys=True).encode()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        z.writestr("meta.npy", npy("|u1", (len(m),), m))
        z.writestr("state.npy", npy("<f4", (rows, 14), b"\0" * (rows * 14 * 4)))
        z.writestr("action.npy", npy("<f4", (rows, 14), b"\0" * (rows * 14 * 4)))
    return path


def cell(run: Path, shift: str, scen: str, seed: int, split="train", phase="day", success=True, source=None,
         attempts=None, calls=None, meta_seed=None, rec=True) -> Path:
    task, cond, prof = scen.split("/")
    d = run / "shared" / shift / f"{task}-{cond.replace(':', '_')}-{prof}-s{seed}"
    d.mkdir(parents=True, exist_ok=True)
    fl = {"scenario": scen, "cell_seed": seed, "split": split, "phase": phase}
    if source:
        fl["vla_record"] = {"hz": 15, "px": 96, "source": source}
    (d / "spec.json").write_text(json.dumps({"policy": "scripted", "floor": fl, "jh": {"split": split}}))
    res = {"success": success, "hook_results": {"crystal": {"attempts": attempts or [{"n": 1, "success": success}]}}}
    (d / "result.json").write_text(json.dumps(res))
    (d / "jev_calls.jsonl").write_text("".join(json.dumps(c) + "\n" for c in calls or []))
    if rec:
        fake_episode(d / "vla_rec/episode.npz", {"split": "train", "seed": meta_seed or seed, "scenario": scen,
                                                 "instruction": WO, "scene": "bench", "lighting": "normal",
                                                 "source": source or "shifts"})
    return d


class InstructionTest(unittest.TestCase):
    def test_verbs_and_objects(self):
        p = VD.parse_instruction("Open the furnace door, take the alumina boat out of the furnace, then place it on "
                                 "the bench")
        self.assertEqual(p, {"verbs": ["open/close", "place"], "objects": ["door", "boat"]})
        p = VD.parse_instruction("Push the alumina boat into the furnace, close the furnace door, then switch the "
                                 "furnace on")
        self.assertEqual(p["verbs"], ["push/slide", "open/close", "press/turn"])
        self.assertEqual(VD.parse_instruction("Pick up a white ball from the carton, turn it in front of the other "
                                              "wrist camera")["verbs"], ["place", "reorient/stand-up"])
        self.assertEqual(VD.parse_instruction("Hang the pack on its hook")["verbs"], ["hang"])
        self.assertEqual(VD.parse_instruction("")["verbs"], [])

    def test_goal_prefix_keeps_the_verb(self):
        for goal in VK.GOALS:
            text = VK.instruction(WO, goal)
            self.assertIn("place", VD.parse_instruction(text)["verbs"], goal)

    def test_veil_clean_and_verb_for_every_shipped_prompt(self):
        from veil import core as VEIL
        from vla import archive as A
        for text in {e["instruction"] for e in A.load()["episodes"]}:
            self.assertEqual(VEIL.lint(text), [], text)
            self.assertTrue(VD.parse_instruction(text)["verbs"], text)


class ScanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = Path(self.tmp.name) / "lineage-x"
        self.run.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def scan(self):
        probs = []
        recs = VD.scan_run(self.run, EXAM, families=FAMILIES, ledger={}, problems=probs)
        return {r["seed"]: r for r in recs}, {p["cell"].rsplit("-s", 1)[-1]: p["reason"] for p in probs}

    def test_sources_and_refusals(self):
        cell(self.run, "day-a", "P4a/nominal/reg", 940100)
        cell(self.run, "day-a", "P4a/nominal/reg", 940101, attempts=[
            {"n": 1, "success": False, "jev_next": {"src": "l2", "action": "REGRASP"}}, {"n": 2, "success": True}])
        cell(self.run, "rehearse-base-x", "P4a/nominal/hard", 940120, phase="rehearse", attempts=[
            {"n": 1, "success": False, "jev_next": {"src": "l1", "action": "RETRY_STAGE"}},
            {"n": 2, "success": True, "t0": 30.0}],
             calls=[{"kind": "decide", "src": "l2j", "ok": True, "choice": "REPLAN_TO_OBSERVED", "t_apply": 20.0}])
        cell(self.run, "teacher-1", "P4a/nominal/hard", 940121, source="teacher")
        cell(self.run, "day-a", "P4a/v2:hand_push_target/reg", 940140)
        cell(self.run, "day-a", "P4a/nominal/reg", 940102, success=False)
        cell(self.run, "day-a", "P4a/nominal/reg", 940103, attempts=[
            {"n": 1, "success": False, "jev_next": {"src": "l2", "action": "GIVE_UP"}}, {"n": 2, "success": True}])
        cell(self.run, "day-a", "P4a/nominal/reg", 960010, split="dev")            # a dev cell
        cell(self.run, "day-a", "P4a/nominal/reg", 960011)                          # a dev seed claiming train
        cell(self.run, "day-heldout-a", "P4a/nominal/reg", 940104)                  # a held-out-looking path
        cell(self.run, "day-a", "P4a/v2:surface_slippery/reg", 940180)              # physics class
        cell(self.run, "day-a", "P4a/nominal/reg", 940105, meta_seed=940106)        # the recording disagrees
        cell(self.run, "day-a", "P4a/nominal/reg", 940107, phase="final")
        cell(self.run, "day-a", "P4a/nominal/reg", 940108, rec=False)               # no recording: not scanned
        dev = self.run / "rounds/g1/shifts/dev-off/P4a-nominal-reg-s940109"
        (dev / "vla_rec").mkdir(parents=True)
        ok, why = self.scan()
        self.assertEqual(sorted(ok), [940100, 940101, 940103, 940120, 940121, 940140])
        self.assertEqual(ok[940100]["source"], "shifts")
        self.assertEqual(ok[940101]["source"], "recovered")
        self.assertEqual(ok[940120]["source"], "recovered")          # Jane (l2j) in jev_calls before the win
        self.assertEqual(ok[940103]["source"], "shifts")             # a give-up is no recovery
        self.assertEqual(ok[940121]["source"], "teacher")
        self.assertEqual(ok[940100]["rows"], 30)
        self.assertEqual(ok[940100]["verbs"], ["place"])
        self.assertEqual(ok[940140]["condition"], "v2:hand_push_target")
        self.assertIn("did not succeed", why["940102"])
        self.assertIn("split", why["960010"])
        self.assertIn("seed", why["960011"])
        self.assertIn("heldout", why["940104"])
        self.assertIn("physics", why["940180"])
        self.assertIn("disagrees", why["940105"])
        self.assertIn("phase", why["940107"])
        self.assertNotIn("940108", why)
        self.assertNotIn("940109", why)

    def test_lineage3_has_no_recordings(self):
        run = Path("/data/jane-hegemon/runs/lineage-3")
        if not run.is_dir():
            self.skipTest("no lineage-3 run here")
        self.assertEqual(VD.scan_run(run, EXAM, families=FAMILIES, ledger={}), [])


def arc_index():
    files = {}
    for i, (task, sub, hold) in enumerate([("P4a", "nominal", False), ("P5", "nominal", False), ("P5", "dagger", False),
                                           ("P4a", "labday", True)]):
        name = f"{sub}-{i:06d}.npz"
        files[name] = {"sha256": "c" * 64, "bytes": 10, "meta": {
            "source": "corrections" if sub == "dagger" else "archive", "task": task, "scenario": f"archive/{sub}/{task}",
            "seed": 3000 + i, "split": "train", "instruction": WO, "verbs": ["place"], "objects": ["ball"],
            "scene": "lab bench", "lighting": "normal", "condition": "nominal", "rows": 100, "holdback": hold,
            "archive_id": f"{sub}/{i:06d}"}}
    return {"archive_sha256": "b" * 64, "files": files}


def lineage_recs():
    return [{"source": "shifts", "task": "P4a", "split": "train", "scene": "bench", "lighting": "normal",
             "verbs": ["place"], "objects": ["ball"], "condition": "nominal", "rows": 50, "holdback": False,
             "seed": 940100 + i} for i in range(3)] + \
           [{"source": "recovered", "task": "P4a", "split": "train", "scene": "bench", "lighting": "dim",
             "verbs": ["place"], "objects": ["ball"], "condition": "v2:hand_push_target", "rows": 50,
             "holdback": False, "seed": 940140}]


class SelectTest(unittest.TestCase):
    def cfg(self, **data):
        return VK.check_config({"data": data}, KEY)

    def test_weights_holdback_tasks(self):
        sel = VD.select(self.cfg(rebalance="none"), KEY, arc_index(), lineage_recs(), seed=1)
        self.assertEqual(sel["counts"]["train"], 7)
        self.assertEqual(len(sel["holdback"]), 1)
        self.assertTrue(all(not r["holdback"] for r in sel["train"]))
        w = {r["source"]: r["weight"] for r in sel["train"]}
        self.assertEqual(w, {"archive": 0.5, "corrections": 0.5, "shifts": 1.0, "recovered": 2.0})
        sel = VD.select(self.cfg(rebalance="none", sources={"shifts": 1.0, "archive": 0.0}), KEY, arc_index(),
                        lineage_recs())
        self.assertEqual(sel["counts"]["by_source"], {"shifts": 3})
        sel = VD.select(self.cfg(rebalance="none", tasks="same"), KEY, arc_index(), lineage_recs(), exam=EXAM)
        self.assertEqual({r["task"] for r in sel["train"]}, {"P4a"})

    def test_rebalance_scene(self):
        sel = VD.select(self.cfg(rebalance="scene", max_share=0.5), KEY, arc_index(), lineage_recs(), seed=3)
        scenes = [r["scene"] for r in sel["train"]]
        self.assertLessEqual(max(scenes.count(s) for s in set(scenes)) / len(scenes), 0.5)
        self.assertEqual(sel, VD.select(self.cfg(rebalance="scene", max_share=0.5), KEY, arc_index(), lineage_recs(),
                                        seed=3))

    def test_archive_pinned_by_the_key(self):
        bad = {**arc_index(), "archive_sha256": "d" * 64}
        with self.assertRaises(ValueError):
            VD.select(self.cfg(), KEY, bad, [])
        nokey = VK.check_key({"encoder": {"name": "e", "sha256": "a" * 64}})
        self.assertEqual(VD.select(self.cfg(rebalance="none"), nokey, arc_index(), [])["counts"]["train"], 0)

    def test_diversity(self):
        sel = VD.select(self.cfg(rebalance="none"), KEY, arc_index(), lineage_recs())
        d = VD.diversity(sel)
        ax = d["episodes"]["axes"]
        self.assertEqual(set(ax), {"task", "verb", "object", "scene_lighting", "condition"})
        self.assertEqual(ax["verb"]["effective"], 1.0)
        self.assertEqual(ax["task"]["distinct"], 2)
        self.assertEqual(ax["scene_lighting"]["distinct"], 3)
        self.assertIsNone(d["vendi"])
        d = VD.diversity(sel, embed_fn=lambda items: [[float(i % 3 == j) for j in range(3)] for i in range(len(items))])
        self.assertEqual(d["vendi"]["n"], 7)
        self.assertGreater(d["vendi"]["score"], 1.0)


if __name__ == "__main__":
    unittest.main()
