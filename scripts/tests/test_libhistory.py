"""scripts/libhistory.py on a fake run root: one commit per night (shipped and kept), parents = the input library,
tags, champion/main branches, the sealed check on night reports, large files by manifest only, voided rounds, smoke runs
skipped, and an idempotent second sync that only adds the new night.

    timeout 300 python3 -m unittest discover -s scripts/tests -p test_libhistory.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("libhistory_under_test", REPO / "scripts" / "libhistory.py")
LH = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = LH              # dataclasses look the module up by name
spec.loader.exec_module(LH)


def write(p: Path, text: str | bytes) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    (p.write_bytes if isinstance(text, bytes) else p.write_text)(text)
    return p


def lib(d: Path, files: dict[str, str | bytes]) -> Path:
    write(d / "library" / "__init__.py", "")
    for k, v in files.items():
        write(d / k, v)
    return d


class LibHistoryTest(unittest.TestCase):
    def setUp(self):
        if not shutil.which("git"):
            self.skipTest("git not installed")
        self.root = Path(tempfile.mkdtemp(prefix="libhist-"))
        self.env = mock.patch.dict(os.environ, {"JH_ROOT": str(self.root), "JH_LIBHISTORY_REPO": "",
                                                "JH_LIBHISTORY_INDEX": ""})
        self.env.start()
        self.base = lib(self.root / "libs" / "base-r1", {"library/r1.py": "R = 1\n# withheld 940000\n",
                                                         "models/hand_r1.json": "{}"})
        self.sha_in = LH.files_sha(self.base)
        self.ts = 0

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def night(self, lineage: int, rnd: str, shipped: bool, ws_files: dict, report: str = "# night\nall good\n",
              cand: str | None = None, gen: int = 1, rehearsals: int = 1, candidates: dict | None = None,
              library_in: Path | None = None) -> Path:
        run = self.root / "runs" / f"lineage-{lineage}"
        nd = run / "rounds" / rnd / "night"
        lib(nd / "workspace" / "lib", {"library/r1.py": "R = 1\n", "models/hand_r1.json": "{}", **ws_files})
        for k, v in (candidates or {}).items():
            write(nd / "workspace" / "lib-candidates" / k, v)
        write(nd / "workspace" / "shiftlogs" / "calls.jsonl", "{}\n")           # never committed
        write(nd / "rehearsals" / "rehearsal-1.json", "{}")                     # never committed
        write(nd / "report.md", report)
        libin = library_in or self.base
        out = self.root / "libs" / "rounds" / f"lineage-{lineage}" / rnd
        shutil.copytree(nd / "workspace" / "lib" if shipped else libin, out)
        cand = cand or rnd.split(".n")[0]
        k = int(rnd.split(".n")[1]) if ".n" in rnd else 0
        nj = {"candidate": cand, "library_in": str(libin), "library_out": str(out), "shipped": shipped,
              "ship_reason": "ok" if shipped else "last rehearsal wins - losses = -1 < 0",
              "library_sha_in": LH.files_sha(libin), "library_sha_out": LH.files_sha(out),
              "version_out": "r2" if shipped else "r1", "usd": 1.5, "llm_usd": 1.0, "rehearsal_usd": 0.5,
              "wall_s": 600, "rehearsal": {"wins": 3, "losses": 1 if shipped else 4},
              "rehearsals": [{"n": i + 1, "id": f"r{i}", "status": "ok", "orders": 4, "sha": "abc", "wins": 3,
                              "losses": 1, "paired": 4} for i in range(rehearsals)],
              "workspace": {"library_copy": {"py": ["__init__.py", "r1.py"], "models": ["hand_r1.json"]}}}
        write(nd / "night.json", json.dumps(nj))
        self.ts += 1
        ev = {"ts": f"2026-11-17T0{self.ts}:00:00Z", "event": "dream-finished", "gen": gen,
              "examDigest": f"digest{lineage}", "candidate": cand, "night": k}
        with open(write(run / "events.jsonl", "") if not (run / "events.jsonl").exists() else run / "events.jsonl",
                  "a") as f:
            f.write(json.dumps(ev) + "\n")
        t = LH.parse_ts(ev["ts"])
        os.utime(nd / "night.json", (t, t))
        return nd

    def state(self, lineage: int, champion: str = "g0-jane-harness-seed", **extra):
        write(self.root / "runs" / f"lineage-{lineage}" / "state.json",
              json.dumps({"examDigest": f"digest{lineage}", "champion": {"id": champion}, "promotions": [],
                          "memory": [{"id": "g1-aaaa", "label": "mine-first"}], **extra}))

    def git(self, *a: str) -> str:
        return subprocess.run(["git", "--git-dir", str(self.root / "library.git"), *a], capture_output=True,
                              text=True, check=True, timeout=60).stdout

    def sync(self):
        with mock.patch("sys.stdout"):
            self.assertEqual(LH.main(["sync"]), 0)

    def test_backfill_tags_branches_and_idempotent(self):
        self.state(1)
        self.night(1, "g0-jane-harness-seed", True, {"library/r2.py": "R = 2\n", "library/test_r2.py": "x = 1\n",
                                                     "models/big.bin": b"\0" * (LH.MAX_BLOB + 10)}, gen=0)
        self.night(1, "g1-aaaa", False, {"library/r2.py": "R = 22\n"},
                   report="# night\nthe exam seed 960123 was hard\n", candidates={"r2_alt.py": "R = 3\n"})
        write(self.root / "runs" / "lineage-1" / "rounds" / "g1-aaaa" / "instrument-void.json",
              json.dumps({"reason": "bad gate", "by": "op", "ts": "t"}))
        write(self.root / "runs" / "lineage-1" / "ended.json", json.dumps({"adopted": True}))
        # lineage 2: seeded from base via seed-library.json; one kept night where Jane wrote nothing new
        self.state(2)
        shutil.copytree(self.base, self.root / "runs" / "lineage-2" / "seed-library")
        write(self.root / "runs" / "lineage-2" / "seed-library.json",
              json.dumps({"library_sha": self.sha_in, "library": str(self.base)}))
        nd = self.night(2, "g0-jane-harness-seed", False, {}, gen=0, rehearsals=0)
        nj = json.loads((nd / "night.json").read_text())
        nj["library_in"] = str(self.root / "runs" / "lineage-2" / "seed-library")
        (nd / "night.json").write_text(json.dumps(nj))
        # a smoke run is never recorded
        self.night(99, "x", True, {"library/r2.py": "smoke\n"})
        shutil.move(str(self.root / "runs" / "lineage-99"), str(self.root / "runs" / "smoke-real-1"))
        self.sync()

        r = LH.refs()
        nights = sorted(k for k in r if k.startswith("refs/nights/"))
        self.assertEqual(nights, ["refs/nights/lineage-1/g0-jane-harness-seed", "refs/nights/lineage-1/g1-aaaa",
                                  "refs/nights/lineage-2/g0-jane-harness-seed"])
        base_c = r[f"refs/tags/base/{self.sha_in}"]
        shipped = r["refs/tags/shipped/lineage-1/g0-jane-harness-seed"]
        self.assertEqual([k for k in r if k.startswith("refs/tags/shipped/")],
                         ["refs/tags/shipped/lineage-1/g0-jane-harness-seed"])
        self.assertEqual(r["refs/heads/champion/lineage-1"], shipped)       # the seed champion's shipped night
        self.assertEqual(r["refs/tags/adopted/lineage-1"], shipped)
        self.assertEqual(r["refs/heads/champion/lineage-2"], base_c)        # nothing shipped: the seed library
        self.assertEqual(r["refs/heads/main"], base_c)                      # newest lineage's champion
        for ref in nights:                                                   # every night's parent = its input
            self.assertEqual(self.git("rev-parse", ref + "^").strip(), base_c)
        self.assertEqual(self.git("rev-list", "--count", "--all").strip(), "4")
        # shipped tree: library + small models + manifest; the big file only in models.json; no logs
        files = self.git("ls-tree", "-r", "--name-only", shipped).split()
        self.assertEqual(sorted(files), ["NIGHT-REPORT.md", "library/__init__.py", "library/r1.py", "library/r2.py",
                                         "library/test_r2.py", "models.json", "models/hand_r1.json"])
        man = json.loads(self.git("show", f"{shipped}:models.json"))
        big = [m for m in man if m["path"] == "models/big.bin"][0]
        self.assertFalse(big["committed"])
        self.assertEqual(big["bytes"], LH.MAX_BLOB + 10)
        msg = self.git("log", "-1", "--format=%B", shipped)
        self.assertTrue(msg.startswith("lineage 1 gen 0 seed night 0: shipped (3\u22121 \u00d71)"), msg)
        self.assertIn(f"Library: {self.sha_in} -> ", msg)
        self.assertIn("Exam digest: digest1", msg)
        self.assertIn("Author: Jane night runner", self.git("log", "-1", "--format=Author: %an <%ae> / %cn", shipped))
        self.assertIn("/ Hegemon bookkeeping", self.git("log", "-1", "--format=Author: %an <%ae> / %cn", shipped))
        # kept + voided + sealed report left out; the revised library and lib-candidates are there
        kept = r["refs/nights/lineage-1/g1-aaaa"]
        kmsg = self.git("log", "-1", "--format=%B", kept)
        self.assertIn("kept (3\u22124 \u00d71)", kmsg.splitlines()[0])
        self.assertIn("mine-first", kmsg.splitlines()[0])
        self.assertIn("Voided: yes", kmsg)
        self.assertIn("left out (sealed check", kmsg)
        self.assertNotIn("960123", kmsg)
        kfiles = self.git("ls-tree", "-r", "--name-only", kept).split()
        self.assertNotIn("NIGHT-REPORT.md", kfiles)
        self.assertIn("lib-candidates/r2_alt.py", kfiles)
        self.assertEqual(self.git("show", f"{kept}:library/r2.py"), "R = 22\n")
        # kept night with nothing new: the parent's tree + the report only
        none = r["refs/nights/lineage-2/g0-jane-harness-seed"]
        self.assertEqual(self.git("diff", "--name-only", base_c, none).split(), ["NIGHT-REPORT.md"])
        self.assertIn("no new library", self.git("log", "-1", "--format=%B", none))
        # index
        idx = json.loads((self.root / "library-index.json").read_text())
        self.assertEqual(len(idx["rows"]), 4)
        row = [x for x in idx["rows"] if x["commit"] == shipped][0]
        self.assertEqual((row["lineage"], row["gen"], row["night"], row["shipped"], row["adopted"], row["w"], row["l"]),
                         (1, 0, 0, True, True, 3, 1))
        self.assertGreater(row["insertions"], 0)
        for k in ("commit", "parent", "candidate", "round", "files_changed", "deletions", "at"):
            self.assertIn(k, row)

        # second sync: nothing changes, the index file included
        before = LH.refs()
        idx_bytes = (self.root / "library-index.json").read_bytes()
        self.sync()
        self.assertEqual(LH.refs(), before)
        self.assertEqual((self.root / "library-index.json").read_bytes(), idx_bytes)
        # a new night (night 1 of the lineage-2 seed, shipped) is added; the champion branch moves to it
        self.night(2, "g0-jane-harness-seed.n1", True, {"library/r2.py": "R = 9\n"}, gen=0)
        self.sync()
        after = LH.refs()
        self.assertEqual(len([k for k in after if k.startswith("refs/nights/")]), 4)
        new = after["refs/nights/lineage-2/g0-jane-harness-seed.n1"]
        self.assertEqual(after["refs/heads/champion/lineage-2"], new)
        self.assertEqual(after["refs/heads/main"], new)
        self.assertEqual(after["refs/tags/shipped/lineage-2/g0-jane-harness-seed.n1"], new)
        for k, v in before.items():
            if k.startswith(("refs/nights/", "refs/tags/")):
                self.assertEqual(after[k], v)

    def test_rebuild_is_deterministic(self):
        self.state(1)
        self.night(1, "g1-aaaa", True, {"library/r2.py": "R = 2\n"})
        self.sync()
        first = LH.refs()
        shutil.rmtree(self.root / "library.git")
        self.sync()
        self.assertEqual(LH.refs(), first)

    def test_sealed_hits(self):
        self.assertEqual(LH.sealed_hits("the twin rehearsal and my held-out check"), 0)
        self.assertGreater(LH.sealed_hits("the exam"), 0)
        self.assertGreater(LH.sealed_hits("token Fabc-0123abcd"), 0)
        self.assertGreater(LH.sealed_hits("task T302 cold"), 0)


if __name__ == "__main__":
    unittest.main()
