"""vla/archive.py (the archive audit) and vla/shards.py (index, meta), stdlib only (D59)."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from vla import archive as A
from vla import shards as S
from vla.data import parse_instruction

PROMPTS = {"P4a": "Pick up the white ball from the dish, then place the ball in the alumina boat",
           "P1": "Pick up a white ball from the carton, turn it in front of the other wrist camera, then place the ball in the dish",
           "P5": "Open the furnace door, take the alumina boat out of the furnace, then place it on the bench"}
INFO = {"chunks_size": 1000, "data_path": "data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet",
        "video_path": "videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4"}
FAMILIES = {
    "hand": 'X(name="hand_push_target", family="hand", train_ok=True)\n',
    "sensing": 'A = (Dropouts("camera_dropouts", "sensing",\n  "x"), Light("light_dim_steps", "sensing", "y"))\n',
    "scene": 'B = (ExtraBall("extra_ball", "scene", "z"),)\n',
    "physics": 'C = (BallMass("ball_mass", "physics", "m"),)\n',
    "temporal": 'D = (T(\n        "restart_early", "temporal",\n "r"), T("stall_short", "temporal", "s"))\n',
    "compound": '_c("cmp_heavy_restart", ["ball_mass", "restart_early"])\n',
}
TRAIN_OK = ["ball_mass", "camera_dropouts", "extra_ball", "hand_push_target", "light_dim_steps", "restart_early",
            "stall_short", "mystery"]


def ep(i, task, seed, **kw):
    e = {"episode_index": i, "task_id": task, "seed": seed, "split": "train", "length": 300, "tasks": [PROMPTS[task]],
         "is_episode_successful": True, "fk_vs_physx_mm": 0.02, "randomization": {"split": "train",
         "light": {"highbay_scale": 1.0}}, "chaos": None, "chaos_dr": None, "source_dataset": f"src_{task}"}
    e.update(kw)
    return e


def lab_tree(root: Path) -> Path:
    lab = root / "lab" / "cb81121"
    (lab / "learning/data/holdout").mkdir(parents=True)
    (lab / "learning/data/holdout/T1_P4a.json").write_text(json.dumps({"episodes": [{"seed": 3013}]}))
    v2 = lab / "learning/chaos/v2"
    v2.mkdir(parents=True)
    for fam, src in FAMILIES.items():
        (v2 / f"{fam}.py").write_text(src)
    (v2 / "train_ok.json").write_text(json.dumps({"train_ok": TRAIN_OK, "unseen": ["cmp_heavy_restart"]}))
    return lab


def write_subset(d: Path, eps: list, prompts=PROMPTS, extra_manifest=None, cams=True, snapshot=False):
    (d / "meta").mkdir(parents=True)
    (d / "meta/info.json").write_text(json.dumps(INFO))
    (d / "meta/tasks.jsonl").write_text("".join(json.dumps({"task_index": i, "task": t, "task_ids": [k]}) + "\n"
                                                for i, (k, t) in enumerate(prompts.items())))
    (d / "meta/episodes.jsonl").write_text("".join(json.dumps(e) + "\n" for e in eps))
    if snapshot:
        (d / "meta/snapshot.json").write_text(json.dumps({"cutoff": "2026-11-16T10:06:00Z"}))
    lines = []
    for e in eps:
        i = e["episode_index"]
        rels = [INFO["data_path"].format(episode_chunk=0, episode_index=i)]
        if cams:
            rels += [INFO["video_path"].format(episode_chunk=0, video_key=k, episode_index=i) for k in A.CAM_KEYS.values()]
        lines += [f"{hashlib.sha256(r.encode()).hexdigest()}  {r}" for r in rels]
    (d / "SHA256SUMS").write_text("\n".join(lines) + "\n")
    sums_sha = hashlib.sha256((d / "SHA256SUMS").read_bytes()).hexdigest()
    man = {"id": d.name, "s3": "s3://b/" + d.name + "/", "builder_commit": "abc", "published_utc": "x",
           "sha256sums_sha256": sums_sha, "summary": {"skipped": [{"why": "not a successful correction"}]}}
    man.update(extra_manifest or {})
    (d / "manifest.json").write_text(json.dumps(man))
    return hashlib.sha256((d / "manifest.json").read_bytes()).hexdigest(), sums_sha


def meta_tree(root: Path, subsets: dict) -> Path:
    meta = root / "meta"
    pins, sums = {}, []
    for name, eps in subsets.items():
        path = A.SUBSETS[name][0]
        ms, ss = write_subset(meta / path, eps, snapshot=(name == "dagger"))
        if name != "dagger":
            pins[name] = {"manifest_sha256": ms, "sha256sums_sha256": ss}
            sums += [f"{ms}  {name}/manifest.json", f"{ss}  {name}/SHA256SUMS"]
    rootm = {"id": "bakeoff_p2a", "s3": "s3://b/bakeoff_p2a/", "builder_commit": "9b78", "cutoff_utc": "c",
             "built_utc": "b", "filters": {}, "excluded": {}, "subsets": pins}
    (meta / "bakeoff_p2a").mkdir(parents=True, exist_ok=True)
    (meta / "bakeoff_p2a/manifest.json").write_text(json.dumps(rootm))
    (meta / "bakeoff_p2a/SHA256SUMS").write_text("\n".join(sums) + "\n")
    return meta


def chaos(scen):
    return {"chaos_dr": {"scenario": scen, "train_ok": True}, "perturbed": True}


SUBSETS = {
    "nominal": [ep(0, "P4a", 3000), ep(1, "P1", 3001), ep(2, "P5", 3007, split="val_p2"), ep(3, "P5", 3013),
                ep(4, "P5", 950000), ep(5, "P5", 5000), ep(6, "P5", 3002, is_episode_successful=False),
                ep(7, "P5", 3003, length=50), ep(8, "P5", 3004, randomization={"split": "dev"})],
    "chaos_dr": [ep(0, "P4a", 700000, **chaos("camera_dropouts")), ep(1, "P4a", 700001, **chaos("ball_mass")),
                 ep(2, "P4a", 700002, **chaos("restart_early")), ep(3, "P4a", 700003, **chaos("cmp_heavy_restart")),
                 ep(4, "P4a", 700004, **chaos("mystery")), ep(5, "P4a", 700005, **chaos("light_dim_steps")),
                 ep(6, "P4a", 700006, chaos_dr={"scenario": "extra_ball"}, perturbed=False)],
    "labday": [ep(0, "P4a", 600027, chain_seed=600027, split="val_p2"), ep(1, "P5", 600040, chain_seed=600040)],
    "dagger": [ep(0, "P5", 401000, success=True, takeover={"correction_ok": True}, correction_rows=40,
                  takeover_reason="slip"),
               ep(1, "P5", 401001, success=True, takeover={"correction_ok": False}, correction_rows=40)],
}


class ArchiveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.lab = lab_tree(root)
        cls.meta = meta_tree(root, SUBSETS)
        cls.arc = A.audit(cls.meta, cls.lab)
        cls.kept = {e["id"]: e for e in cls.arc["episodes"]}
        cls.why = {x["id"]: x["reason"] for x in cls.arc["excluded"]}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_kept(self):
        self.assertEqual(sorted(self.kept), ["chaos_dr/000000", "chaos_dr/000005", "dagger/000000", "labday/000000",
                                             "labday/000001", "nominal/000000", "nominal/000002"])
        n0 = self.kept["nominal/000000"]
        self.assertEqual(n0["files"]["top"]["key"],
                         "bakeoff_p2a/nominal/videos/chunk-000/observation.images.top/episode_000000.mp4")
        self.assertEqual(n0["verbs"], ["place"])
        self.assertEqual(n0["scene"], "lab bench")
        self.assertEqual(self.kept["chaos_dr/000005"]["lighting"], "dim")
        self.assertEqual(self.kept["dagger/000000"]["source"], "dagger")
        self.assertEqual(self.kept["dagger/000000"]["condition"], "correction/slip")

    def test_holdback(self):
        self.assertTrue(self.kept["nominal/000002"]["holdback"])      # val_p2, seed % 20 == 7
        self.assertTrue(self.kept["labday/000000"]["holdback"])       # chain seed % 20 == 7
        self.assertFalse(self.kept["nominal/000000"]["holdback"])
        self.assertEqual(self.arc["counts"]["holdback"], 2)

    def test_exclusions(self):
        w = self.why
        self.assertIn("task P1", w["nominal/000001"])
        self.assertIn("holdout", w["nominal/000003"])                 # seed in learning/data/holdout/*.json
        self.assertIn("reserved", w["nominal/000004"])                # >= 900000
        self.assertIn("outside the nominal block", w["nominal/000005"])
        self.assertIn("is_episode_successful", w["nominal/000006"])
        self.assertIn("rows", w["nominal/000007"])
        self.assertIn("recording split", w["nominal/000008"])
        self.assertIn("physics", w["chaos_dr/000001"])
        self.assertIn("restart_", w["chaos_dr/000002"])
        self.assertIn("not train_ok", w["chaos_dr/000003"])           # compounds are never train_ok
        self.assertIn("unknown", w["chaos_dr/000004"])                # unsure -> dropped
        self.assertIn("not perturbed", w["chaos_dr/000006"])
        self.assertIn("correction", w["dagger/000001"])

    def test_registry_compound_class(self):
        reg = A.chaos_registry(self.lab)
        self.assertEqual(reg["families"]["cmp_heavy_restart"], "compound")
        self.assertEqual(reg["families"]["restart_early"], "temporal")
        self.assertIsNone(reg["families"]["mystery"])
        self.assertIn("compound", A.chaos_problem("cmp_heavy_restart", {**reg, "train_ok": reg["train_ok"] +
                                                                        ["cmp_heavy_restart"]}))

    def test_seed_guard_reproduced(self):
        hold = frozenset({123456})
        for seed, ok in ((3000, True), (123456, False), (900010, False), (910100, False), (935000, False),
                         (950000, False), (500, False), (-1, False)):
            self.assertEqual(A.seed_guard_refusal(seed, hold) is None, ok, seed)
        self.assertIsNone(A.seed_refusal(401000, "dagger", hold))
        self.assertIn("block", A.seed_refusal(3000, "dagger", hold))

    def test_veil_hit_dropped(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            lab = lab_tree(root)
            meta = meta_tree(root, {"nominal": [ep(0, "P4a", 3000)], "chaos_dr": [], "labday": [], "dagger": []})
            p = meta / "bakeoff_p2a/nominal/meta"
            bad = "Pick up the ball in the sim, then place it in the boat"
            (p / "tasks.jsonl").write_text(json.dumps({"task": bad, "task_ids": ["P4a"]}) + "\n")
            (p / "episodes.jsonl").write_text(json.dumps(ep(0, "P4a", 3000, tasks=[bad])) + "\n")
            arc = A.audit(meta, lab)
            self.assertEqual(arc["episodes"], [])
            self.assertIn("Veil", arc["excluded"][0]["reason"])

    def test_tampered_subset_manifest_refused(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            lab = lab_tree(root)
            meta = meta_tree(root, {"nominal": [ep(0, "P4a", 3000)], "chaos_dr": [], "labday": [], "dagger": []})
            (meta / "bakeoff_p2a/nominal/SHA256SUMS").write_text("0" * 64 + "  x\n")
            with self.assertRaises(ValueError):
                A.audit(meta, lab)

    def test_deterministic_text(self):
        self.assertEqual(A.dumps(self.arc), A.dumps(A.audit(self.meta, self.lab)))
        json.loads(A.dumps(self.arc))


class CommittedArchiveTest(unittest.TestCase):
    """The committed vla/archive.json: forbidden things absent, instructions Veil-clean with a verb."""

    def test_committed(self):
        from veil import core as VEIL
        arc = A.load()
        self.assertEqual(arc["schema"], A.SCHEMA)
        allowed_scen = {k for k, v in arc["rules"]["chaos_classes"].items()
                        if v not in A.FORBIDDEN_FAMILIES and not k.startswith("restart_")}
        for e in arc["episodes"]:
            self.assertNotEqual(e["task"], "P1")
            self.assertTrue(1000 <= e["seed"] < 900000)
            lo, hi = arc["rules"]["seed_blocks"][e["subset"]]
            self.assertTrue(lo <= e["seed"] <= hi, e["id"])
            self.assertEqual(VEIL.lint(e["instruction"]), [], e["id"])
            self.assertEqual(e["verbs"], parse_instruction(e["instruction"])["verbs"])
            self.assertTrue(e["verbs"])
            self.assertEqual(e["holdback"], (e.get("chain_seed") or e["seed"]) % 20 == 7, e["id"])
            if e["subset"] == "chaos_dr":
                self.assertIn(e["condition"].split("/", 1)[1], allowed_scen)
            self.assertEqual(sorted(e["files"]), ["data", "top", "wrist_l", "wrist_r"])
        self.assertEqual(arc["counts"]["kept"], len(arc["episodes"]))

    @unittest.skipUnless((A.META_DIR / "bakeoff_p2a/manifest.json").exists() and A.LAB_DIR.exists(),
                         "archive meta / lab tree not on this host")
    def test_rebuild_matches(self):
        self.assertEqual(A.dumps(A.audit()), A.ARCHIVE_JSON.read_text())


class ShardsTest(unittest.TestCase):
    def test_meta_and_index(self):
        arc = A.load()
        e = next(x for x in arc["episodes"] if x["subset"] == "dagger")
        m = S.episode_meta(e)
        self.assertEqual(m["source"], "corrections")
        self.assertEqual(m["split"], "train")
        self.assertEqual(S.shard_name(e), e["id"].replace("/", "-") + ".npz")
        self.assertEqual(VEIL_LINT(m["instruction"]), [])
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / "_done").mkdir()
            (d / "x.npz").write_bytes(b"abc")
            rec = {"sha256": hashlib.sha256(b"abc").hexdigest(), "bytes": 3, "meta": {**m, "rows": 10, "obs": 5}}
            (d / "_done/x.npz.json").write_text(json.dumps(rec))
            idx = S.build_index(d, "f" * 64)
            self.assertEqual(idx["counts"]["episodes"], 1)
            self.assertEqual(idx["files"]["x.npz"]["sha256"], rec["sha256"])
            (d / "x.npz").write_bytes(b"abd")
            with self.assertRaises(ValueError):
                S.build_index(d, "f" * 64)


def VEIL_LINT(text):
    from veil import core as VEIL
    return VEIL.lint(text)


if __name__ == "__main__":
    unittest.main()
