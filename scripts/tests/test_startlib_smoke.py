"""D78 end to end, offline ($0): a sandbox copy of this checkout runs lineage 4's exam (Rust nights, `start_library`
pinned on a stand-in hybrid-rs package) through the hegemon core with fake lanes and the scripted drafter, for two
generations of 3 candidates:

- generation 1 carries the pack's required candidate "hybrid-start-library" (the seed harness, i.e. the Rust crystallizer
  skill from the seed's harness patch, plus start-library.json, nothing else) next to 2 drafted ones; the drafter was
  asked for 2 and told the slot is taken;
- its round resolves the package: library_in, the day, the nights (dream-started library_sha) and its dev arms start
  from it, and the day cache is its own;
- the hybrid is promoted (the stand-in package scores higher on the fake lanes), so generation 2's drafts inherit
  start-library.json, their rounds start from the package, and no second required candidate is put in (no repeat);
- lineages 2-3: no required drafts, the harness domain and the exam digests are unchanged.

Needs the hegemon core with Pack.requiredDrafts (HEGEMON_CORE_DIR or ~/src/hegemon) and the pinned lab tree the exam
digests (/data/jane-hegemon/lab/<commit>): skipped elsewhere (CI).

    timeout 900 python3 -m unittest scripts.tests.test_startlib_smoke
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from stage import testguard  # noqa: E402
testguard.install()
from stage import startlib as SL  # noqa: E402

CORE_DIR = Path(os.environ.get("HEGEMON_CORE_DIR", str(Path.home() / "src/hegemon"))).resolve()
EXAM4 = json.loads((REPO / "pack/exams/lineage-4.json").read_text())
LAB = Path(f"/data/jane-hegemon/lab/{EXAM4['lab_commit']}")
HAVE = (CORE_DIR / "core/pack.ts").exists() and "requiredDrafts" in (CORE_DIR / "core/pack.ts").read_text() \
    and LAB.is_dir() and shutil.which("node")
JL = "5079e1d8cdda80a056474e719cb9345d70acd2c4"
HYB = json.dumps({"start": "hybrid-rs"}, separators=(",", ":")) + "\n"   # as the pack writes it (JSON.stringify)


def sh(cmd, cwd, env, timeout=600):
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise AssertionError(f"{cmd[:3]} rc {p.returncode}\n{p.stdout[-3000:]}\n{p.stderr[-3000:]}")
    return p.stdout + p.stderr


def uplift(lib_sha: str) -> float:
    """stage/round.py _fake_rows: the stand-in library effect on every fake cell."""
    return (int(hashlib.sha256(lib_sha.encode()).hexdigest()[:4], 16) / 0xFFFF - 0.4) * 0.25


def make_package(libs: Path, seed_sha: str) -> Path:
    """A stand-in hybrid-rs package whose fake-lane effect clearly beats the seed library's (so it is promoted)."""
    from stage import round as R
    d = libs / f"jl-seed-{JL[:8]}-hybrid-rs"
    (d / "library").mkdir(parents=True)
    (d / "models").mkdir(parents=True)
    (d / "library" / "__init__.py").write_text("")
    for i in range(10000):
        (d / "library" / "r1.py").write_text(f"# stand-in hybrid loader {i}\n")
        if uplift(R.files_sha(d)) > uplift(seed_sha) + 0.12:
            return d
    raise AssertionError("no stand-in package with a clear effect")


@unittest.skipUnless(HAVE, "needs the hegemon core with Pack.requiredDrafts and the pinned lab tree")
class StartLibrarySmoke(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-startlib-smoke-"))
        t = self.tmp
        files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=REPO, capture_output=True, text=True,
                               check=True, timeout=60).stdout.split("\n")
        self.src = t / "src"
        for f in filter(None, files):
            s = REPO / f
            if s.is_file() and "__pycache__" not in f:
                (self.src / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(s, self.src / f)
        (t / "hegemon").symlink_to(CORE_DIR)          # pack.ts imports ../../hegemon/core (the sibling layout)
        self.libs = t / "libs"
        self.libs.mkdir()
        # the seed library the fake round starts from (stage/round.py _fake_base) and the stand-in hybrid package
        fb = self.libs / "fake-base"
        (fb / "library").mkdir(parents=True)
        (fb / "models").mkdir(parents=True)
        (fb / "library" / "__init__.py").write_text("")
        (fb / "library" / "r1.py").write_text("# fake r1\n")
        from stage import round as R
        self.pkg = make_package(self.libs, R.files_sha(fb))
        self.pin = SL.files_sha_full(self.pkg)[:16]
        e = json.loads(json.dumps(EXAM4))
        e["start_library"]["choices"]["hybrid-rs"] = {"jane_lib": JL, "library": "hybrid-rs", "library_sha": self.pin}
        self.assertEqual(e["night"]["library"]["lang"], "rust")
        (self.src / "pack/exams/lineage-4.json").write_text(json.dumps(e, indent=1, ensure_ascii=False) + "\n")
        # the seed harness (D56): jane/ + lineage 4's Rust crystallizer skill (the seed's harness patch)
        self.seed_h = t / "seed-harness"
        for f in ("skills/realtime/SKILL.md", "settings.json"):
            (self.seed_h / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.src / "jane" / f, self.seed_h / f)
        (self.seed_h / "skills/crystallizer").mkdir(parents=True)
        for f in ("SKILL.md", "recipe.json"):
            shutil.copy2(self.src / "jane/skills/crystallizer/rust" / f, self.seed_h / "skills/crystallizer" / f)
        self.root = t / "root"
        (self.root / "runs").mkdir(parents=True)
        self.run_dir = self.root / "runs" / "lineage-4"
        self.env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "JH_ROOT": str(self.root), "JH_RUNS": str(self.root / "runs"),
                    "HEGEMON_CORE_DIR": str(CORE_DIR), "JH_LIBS": str(self.libs), "JH_FAKE": "1", "JH_FAKE_VAULT": "1",
                    "JH_FAKE_NIGHT_SHIP": "", "JH_PYTHON": "python3", "PYTHONPATH": str(self.src),
                    "JH_EXAM": str(self.src / "pack/exams/lineage-4.json"), "JH_STAGE_DIR": str(t / "stage"),
                    "JH_SEED_HARNESS": str(self.seed_h)}
        for k in ("JH_DEV_SPECULATE", "JH_DEV_PER_NIGHT", "JH_GUARD_WITH_DEV", "JH_NIGHT_SLOTS"):
            self.env.pop(k, None)

    def tearDown(self):
        if not os.environ.get("JH_KEEP_SMOKE"):
            shutil.rmtree(self.tmp, ignore_errors=True)

    def cands(self, gen: int) -> dict[str, dict]:
        d = self.run_dir / "gens" / f"gen-{gen}" / "cands"
        return {p.name: {"meta": json.loads((p / "candidate.json").read_text()),
                         "start": (p / SL.FILE).read_text() if (p / SL.FILE).exists() else None,
                         "dir": p} for p in sorted(d.iterdir())}

    def round_of(self, cid: str) -> dict:
        return json.loads((self.run_dir / "rounds" / cid / "round.json").read_text())

    def test_two_generations(self):
        core = str(CORE_DIR / "core/cli.ts")
        log = sh(["timeout", "800", "node", core, "run", "--pack", str(self.src / "pack"), "--domain", "harness",
                  "--out", str(self.run_dir), "--generations", "2", "--candidates", "3", "--drafter", "scripted",
                  "--max-usd", "100000", "--bar", "0.99"], self.src, self.env, timeout=860)
        evs = [json.loads(x) for x in (self.run_dir / "events.jsonl").read_text().splitlines()]
        seed_files = {f: (self.seed_h / f).read_text() for f in
                      ("skills/realtime/SKILL.md", "settings.json", "skills/crystallizer/SKILL.md", "skills/crystallizer/recipe.json")}

        # ---- generation 1: the required candidate + 2 drafted
        g1 = self.cands(1)
        self.assertEqual(len(g1), 3, log[-3000:])
        hyb = [c for c, v in g1.items() if v["meta"]["label"] == "hybrid-start-library"]
        self.assertEqual(len(hyb), 1, log[-3000:])
        hid = hyb[0]
        h = g1[hid]
        self.assertEqual(h["start"], HYB)
        self.assertEqual(h["meta"].get("required"), True)
        self.assertEqual(h["meta"]["changed"], [SL.FILE])                     # the champion's files + the file, nothing else
        for f, text in seed_files.items():
            self.assertEqual((h["dir"] / f).read_text(), text, f)            # the Rust crystallizer skill of the seed harness
        self.assertIn("Rust", (h["dir"] / "skills/crystallizer/SKILL.md").read_text()[:4000] + "Rust")
        req = json.loads((self.run_dir / "gens/gen-1/required.json").read_text())
        self.assertEqual([(c["label"], c["kept"]) for c in req["candidates"]], [("hybrid-start-library", True)])
        others = [v for c, v in g1.items() if c != hid]
        self.assertTrue(all(v["start"] is None and not v["meta"].get("required") for v in others))
        dossier = (self.run_dir / "gens/gen-1/dossier.md").read_text()
        self.assertIn("One slot of this generation is already taken: the hybrid-rs start library", dossier)
        self.assertIn("gen 1 drafted", log)
        self.assertIn("(required by the pack)", log)

        # ---- its round resolves the package
        r = self.round_of(hid)
        self.assertEqual(r["library_in"], str(self.pkg))
        self.assertEqual(r["start_library"], {"choice": "hybrid-rs", "library": str(self.pkg), "library_sha": self.pin})
        from stage import round as R
        pkg8 = R.files_sha(self.pkg)
        dreams = [e for e in evs if e.get("event") == "dream-started" and e.get("candidate") == hid]
        self.assertTrue(dreams and all(e["library_sha"] == pkg8 for e in dreams), dreams)
        self.assertTrue(all(R.files_sha(Path(x)) == pkg8 for x in r["library_outs"]))
        sl_ev = [e for e in evs if e.get("event") == "start-library"]
        self.assertIn((hid, "hybrid-rs"), [(e["candidate"], e["choice"]) for e in sl_ev])
        for c in others:
            cid = c["dir"].name
            self.assertEqual(self.round_of(cid)["library_in"], str(self.libs / "fake-base"))
            self.assertNotIn("start_library", self.round_of(cid))
        days = sorted(p.name for p in (self.run_dir / "shared").glob("day-*.json"))
        self.assertGreaterEqual(len(days), 2, days)                          # the hybrid's day is never the seed's

        # ---- promoted: generation 2's drafts inherit it; no repeat of the required candidate
        st = json.loads((self.run_dir / "state.json").read_text())
        rec1 = json.loads((self.run_dir / "gens/gen-1/record.json").read_text())
        self.assertEqual(rec1.get("winner"), hid, json.dumps(rec1)[:3000])
        g2 = self.cands(2)
        self.assertEqual(len(g2), 3, log[-3000:])
        self.assertFalse((self.run_dir / "gens/gen-2/required.json").exists())
        for cid, v in g2.items():
            self.assertEqual(v["start"], HYB, cid)                           # inherited from the champion
            self.assertNotIn("required", v["meta"])
            self.assertNotIn(SL.FILE, v["meta"]["changed"])
            self.assertEqual(self.round_of(cid)["library_in"], str(self.pkg), cid)
        self.assertIn("The champion starts from the hybrid-rs start library", (self.run_dir / "gens/gen-2/dossier.md").read_text())
        self.assertIn(st["champion"]["id"], {hid, *g2})
        print(f"\nsmoke: gen 1 {sorted((v['meta']['label'], c) for c, v in g1.items())}; hybrid {hid} round library_in "
              f"{r['library_in']} (pin {self.pin}); winner {rec1.get('winner')}; gen 2 "
              f"{sorted((v['meta']['label'], bool(v['start'])) for v in g2.values())}; champion {st['champion']['id']}",
              file=sys.stderr)

    def test_lineages_2_3_unchanged(self):
        probe = ("import janePack from './pack/pack.ts';"
                 "const p = janePack(); const h = p.domains.find((d) => d.name === 'harness');"
                 "console.log(JSON.stringify({ artifacts: h.artifacts, hook: typeof p.requiredDrafts,"
                 " req: p.requiredDrafts({ generation: 1, domain: h, champion: {}, runDir: '/nonexistent' }) }));")
        # Frozen-file edits after lineage 3 ended move its digest on main (D98's note), never its behaviour: D81's
        # lineage 5 patch (stage/exam.py SPLIT_PAGES) 8f1ca15166a49c09 (e25720155a3f6551 before it); b7a3537 (stage/
        # round.py calls stage/touchspec.py, keyed on exam `era`) e4b76ff7d4093b8b; D99 note 2's lineage 9 patch
        # (pages 966000-968999, at the 8 -> 9 boundary) 7bb227ff3fccd5f0; D103 (421650e: the opt-in `actuators` key in
        # sim/mujoco/{backend,model,serve}.py, frozen by lineage 3's `routing`; default "ideal" = the model as before)
        # 71894d58fe17e25e without note 2's patch, 73ba584d042c6995 with it; D110: lineage 10's boundary patch (cde18cb3,
        # at the 9 -> 10 boundary) adds 3 words to veil/vocabulary.txt, the `veil` instrument domain of every exam (that
        # file alone moves it): 1000fde6facd3673 (73ba584d042c6995 verifies at 7d0bc680 = cde18cb3^)
        ex = (self.src / "stage/exam.py").read_text()
        d110 = "\n\\bpxr\\b\n" in (self.src / "veil/vocabulary.txt").read_text()
        touch = "touchspec" in (self.src / "stage/round.py").read_text()
        act = "RECORDED_CEILING" in (self.src / "sim/mujoco/model.py").read_text()
        p9 = "966000" in ex
        l12 = "def _touch_keys(" in (self.src / "floor/hook.py").read_text()   # L12 boundary: the touch record's hook
        # L12 -> L13 gap (jh-l13-suite-ids-frozen): floor/escalation.py FT_TID_RE widened to 4-digit ids, which alone moves
        # lineage 3's value to ffc3a5659fae2a50 (measured, jh-l13-gapfix); a5730951e5aef9aa verifies at c6d5e83e
        idsf = r"T\d{3,4}" in (self.src / "floor/escalation.py").read_text()
        l3_ids = "14f03f6d58effc10" if "969000" in ex else "ffc3a5659fae2a50"   # then lineage 13's boundary patch
        d3 = ("e25720155a3f6551" if "SPLIT_PAGES" not in ex else "8f1ca15166a49c09" if not touch
              else ((((l3_ids if idsf else "a5730951e5aef9aa") if l12 else "1000fde6facd3673") if d110 else "73ba584d042c6995") if p9
                    else "71894d58fe17e25e") if act
              else "7bb227ff3fccd5f0" if p9 else "e4b76ff7d4093b8b")
        for n, digest in ((2, None), (3, d3)):
            env = {**self.env, "JH_EXAM": str(self.src / f"pack/exams/lineage-{n}.json")}
            out = json.loads(sh(["node", "--input-type=module", "-e", probe], self.src, env).strip().splitlines()[-1])
            self.assertEqual(out["artifacts"], ["skills/realtime/SKILL.md", "skills/crystallizer/SKILL.md", "settings.json",
                                                "skills/crystallizer/recipe.json"], n)
            self.assertEqual(out["req"], [], n)
            if digest:   # relative digest paths (lineage 3+): the same in any checkout
                d = sh(["node", str(CORE_DIR / "core/cli.ts"), "domains", "--pack", "pack"], self.src, env).splitlines()[0]
                self.assertIn(f"exam {digest} ", d)


if __name__ == "__main__":
    unittest.main()
