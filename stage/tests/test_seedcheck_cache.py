"""stage/seedcheck.py's per-source cache and one-read scan: the same answer as the old three-pass grep, cold or warm.
A fake run root only (never ROOT/seeds/used.json)."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from stage import seedcheck as S

REPO = Path(__file__).resolve().parents[2]
L3 = json.loads((REPO / "pack" / "exams" / "lineage-3.json").read_text())


def tricky(d: Path, base: int) -> None:
    """Files that tell grep's view from a naive one: NUL bytes, invalid UTF-8, CRLF, bad JSONL lines, hidden files and
    dirs, symlinked files and dirs (grep -r does not follow them), non-JSON names, "seeds" lists, T<nnn>/ rows."""
    (d / "sub" / ".hid").mkdir(parents=True, exist_ok=True)
    (d / "a.json").write_text(json.dumps({"rows": [{"seed": base + 1}, {"cell_seed": base + 2}], "rng": {"seed": 7}}))
    (d / "b.jsonl").write_text(f'{{"seed":{base + 3}}}\nnot json\n{{"seeds": [{base + 4}, 12]}}\n')
    (d / "sub" / "c.json").write_text(json.dumps({"held": {"seeds": [base + 5]}}, indent=1))
    (d / "sub" / ".hid" / ".d.jsonl").write_text(json.dumps({"scenario": "T123/nominal/reg", "seed": base + 6}) + "\n")
    (d / "crlf.jsonl").write_bytes(f'{{"scenario": "T124/x/y", "cell_seed": {base + 7}}}\r\n{{"seeds": [{base + 8}]}}\r\n'
                                   .encode())
    (d / "nul.json").write_bytes(f'{{"seed": {base + 9}}}\n\x00\x00{{"seed": {base + 10}}}\n{{"seeds": [{base + 11}]}}\n'
                                 .encode())
    (d / "bad-utf8.jsonl").write_bytes(f'{{"seed": {base + 12}}}\n\xff\xfe{{"seed": {base + 13}}}\n'
                                       f'{{"scenario": "T125/a/b", "seed": {base + 14}, "seeds": [{base + 15}]}}\n'.encode())
    (d / "p4a.jsonl").write_text(json.dumps({"scenario": "P4a/nominal/reg", "seed": base + 16, "x": "T999/"}) + "\n")
    (d / "notes.txt").write_text(f'"seed": {base + 17}\n')
    (d / "x.json.lock").write_text(f'{{"seed": {base + 18}}}')
    outside = d.parent.parent / f"outside-{d.name}"
    outside.mkdir(exist_ok=True)
    (outside / "o.json").write_text(json.dumps({"seed": base + 19, "seeds": [base + 20]}))
    os.symlink(outside / "o.json", d / "link.json")
    os.symlink(outside, d / "linkdir")
    (d / "empty.json").write_text("")


class Cache(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-seedcache-"))
        self.root = self.tmp / "root"
        self.cache = self.root / "seeds" / "cache"
        for name, base in (("lineage-2", 980100), ("lineage-4", 980400), ("smoke-x", 980500)):
            (self.root / "runs" / name).mkdir(parents=True)
            tricky(self.root / "runs" / name, base)
        (self.root / "runs" / "lineage-2" / "ended.json").write_text('{"lineage": 2}')
        (self.root / "smoke").mkdir()
        tricky(self.root / "smoke", 980600)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def old(self, d: Path, tids: set[str]):
        return S.scan_dir(d), S.task_seeds_in(d, tids)

    def main(self, *argv) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = S.main([*argv, "--root", str(self.root)])
        return rc, out.getvalue(), err.getvalue()

    def test_one_read_equals_the_old_three_passes_cold_warm_and_batched(self):
        tids = {"T123", "T124", "T125", "T999", "P4a"}
        for batch in (S.BATCH_FILES, 1, 3):
            shutil.rmtree(self.cache, ignore_errors=True)
            with mock.patch.object(S, "BATCH_FILES", batch):
                for name, d in S.source_dirs(self.root, 3):
                    want = self.old(d, tids)
                    for attempt in ("cold", "warm"):
                        r = S.scan_source(name, d, self.cache)
                        self.assertEqual((r.seeds, {k for k in r.tasks if k[0] in tids}), want, (name, attempt, batch))
                        self.assertEqual(r.cached, attempt == "warm" and name == "runs/lineage-2", (name, attempt))
                    self.assertEqual(S.read_recursive(d).seeds, want[0], name)
                    self.assertEqual(S.read_batched(d, S.manifest(d)).seeds, want[0], name)
        seeds = S.scan_dir(self.root / "runs" / "lineage-2")
        self.assertIn(980101, seeds)
        self.assertNotIn(980119, seeds)            # behind a symlink: grep -r does not follow it, nor does the scan

    def test_only_ended_lineage_dirs_are_cached(self):
        for name, d in S.source_dirs(self.root, 3):
            S.scan_source(name, d, self.cache)
        self.assertEqual(sorted(p.name for p in self.cache.iterdir()), ["runs__lineage-2.json"])

    def test_a_changed_source_is_read_again(self):
        d = self.root / "runs" / "lineage-2"
        S.scan_source("runs/lineage-2", d, self.cache)
        self.assertTrue(S.scan_source("runs/lineage-2", d, self.cache).cached)
        # appended in place
        with open(d / "a.json", "a") as f:
            f.write("\n")
        (d / "sub" / "c.json").write_text(json.dumps({"held": {"seeds": [980199]}}))
        r = S.scan_source("runs/lineage-2", d, self.cache)
        self.assertFalse(r.cached)
        self.assertIn(980199, r.seeds)
        self.assertTrue(S.scan_source("runs/lineage-2", d, self.cache).cached)
        # same size, mtime put back: ctime still moves
        p = d / "sub" / "c.json"
        st = p.stat()
        time.sleep(0.02)
        p.write_text(json.dumps({"held": {"seeds": [980198]}}))
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(p.stat().st_size, st.st_size)
        r = S.scan_source("runs/lineage-2", d, self.cache)
        self.assertFalse(r.cached)
        self.assertIn(980198, r.seeds)
        # a new file, a deleted file
        (d / "sub" / "new.jsonl").write_text('{"seed": 980197}\n')
        self.assertIn(980197, S.scan_source("runs/lineage-2", d, self.cache).seeds)
        (d / "sub" / "new.jsonl").unlink()
        r = S.scan_source("runs/lineage-2", d, self.cache)
        self.assertFalse(r.cached)
        self.assertNotIn(980197, r.seeds)

    def test_a_bad_cache_entry_means_read_the_source(self):
        d = self.root / "runs" / "lineage-2"
        want = S.scan_source("runs/lineage-2", d, self.cache).seeds
        p = S.cache_path(self.cache, "runs/lineage-2")
        good = json.loads(p.read_text())
        for bad in ("{", json.dumps({**good, "version": 0}), json.dumps({**good, "seeds": ["980101"]}),
                    json.dumps({**good, "source": "runs/lineage-3"}), json.dumps({**good, "key": "0" * 64}),
                    json.dumps({**good, "tasks": [["T1"]]}), json.dumps([1])):
            p.write_text(bad)
            r = S.scan_source("runs/lineage-2", d, self.cache)
            self.assertFalse(r.cached, bad[:60])
            self.assertEqual(r.seeds, want)

    def test_check_output_is_the_same_cold_warm_and_without_the_cache_and_an_overlap_is_refused(self):
        x = self.tmp / "lineage-3.json"
        x.write_text(json.dumps(L3))
        runs = {}
        for mode in ("no-cache", "cold", "warm"):
            out_dir = self.tmp / mode
            rc, out, err = self.main("--exam", str(x), "--lineage", "3", "--used-out", str(out_dir / "used.json"),
                                     "--against-out", str(out_dir / "against.json"), "--new-out", str(out_dir / "new.json"),
                                     *(["--no-cache"] if mode == "no-cache" else []))
            used = json.loads((out_dir / "used.json").read_text())
            used.pop("generated_at")
            runs[mode] = (rc, [ln for ln in out.splitlines() if "elapsed" not in ln], err, used,
                          (out_dir / "against.json").read_text(), (out_dir / "new.json").read_text())
            timing = [ln for ln in out.splitlines() if "elapsed" in ln]
            self.assertEqual(len(timing), 1, out)
            want = {"no-cache": "0 of 4 sources from the cache (cache off)", "cold": "0 of 4 sources from the cache",
                    "warm": "1 of 4 sources from the cache"}[mode]
            self.assertIn(want, timing[0])
        self.assertEqual(runs["no-cache"][0], 0, runs["no-cache"][2])
        self.assertEqual(runs["no-cache"], runs["cold"])
        self.assertEqual(runs["no-cache"], runs["warm"])
        self.assertFalse((self.root / "seeds" / "used.json").exists())
        # plant lineage 3's first dev seed in the cached (ended) source: refused cold, warm and without the cache
        (self.root / "runs" / "lineage-2" / "sub" / "planted.jsonl").write_text('{"seed": 960004}\n')
        for mode in ("no-cache", "cold", "warm"):
            rc, out, err = self.main("--exam", str(x), "--lineage", "3", "--used-out", str(self.tmp / "p" / "used.json"),
                                     *(["--no-cache"] if mode == "no-cache" else []))
            self.assertEqual(rc, 1, (mode, out))
            self.assertRegex(out, r"runs/lineage-2 +used +\d+ +overlap 1  <-- OVERLAP")

    def test_warm_cache_writes_only_the_cache(self):
        before = sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*"))
        rc, out, err = self.main("--warm-cache")
        self.assertEqual(rc, 0, err)
        self.assertIn("1 ended lineage run dir(s) (runs/lineage-2); 1 entr(ies)", out)
        after = sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*"))
        self.assertEqual(sorted(set(after) - set(before)), ["seeds", "seeds/cache", "seeds/cache/runs__lineage-2.json"])
        rc, out, _ = self.main("--warm-cache")
        self.assertIn("1 of 1 sources from the cache", out)
        self.assertIn("read rate capped at 12 MB/s", out)

    def test_cache_status_is_the_gap_precondition(self):
        rc, out, _ = self.main("--cache-status")
        self.assertEqual(rc, 1)
        self.assertIn("cache warm: 0 of 1 ended sources cached", out)
        self.assertIn("NOT cached: runs/lineage-2", out)
        self.main("--warm-cache")
        rc, out, _ = self.main("--cache-status")
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"cache warm: 1 of 1 ended sources cached .*newest entry 0 min old")
        (self.root / "runs" / "lineage-2" / "late.json").write_text("{}")
        rc, out, _ = self.main("--cache-status")
        self.assertEqual(rc, 1)
        (self.root / "runs" / "lineage-4" / "ended.json").write_text("{}")
        self.main("--warm-cache")
        rc, out, _ = self.main("--cache-status")
        self.assertEqual(rc, 0)
        self.assertIn("2 of 2 ended sources cached", out)

    def test_paced_reads_give_the_same_answer_at_the_capped_rate(self):
        tids = {"T123", "T124", "T125", "T999", "P4a"}
        total = sum(sum(x[1] for x in S.manifest(d)) for _n, d in S.source_dirs(self.root, 3))
        rate = total / 0.5 / 1e6                      # every byte at most twice per source pass: >= ~0.5 s
        with mock.patch.object(S, "PACE", S.Pace(rate)):
            t = time.monotonic()
            for name, d in S.source_dirs(self.root, 3):
                r = S.scan_source(name, d, None if name != "runs/lineage-2" else self.cache)
                self.assertEqual((r.seeds, {k for k in r.tasks if k[0] in tids}), self.old(d, tids), name)
            self.assertGreaterEqual(time.monotonic() - t, 0.45)
        p = S.Pace(10.0)                               # 10 MB/s: 2 MB take >= 0.2 s
        t = time.monotonic()
        p.take(1_000_000)
        p.take(1_000_000)
        self.assertGreaterEqual(time.monotonic() - t, 0.19)

    def test_out_of_time_is_a_clear_refusal(self):
        x = self.tmp / "lineage-3.json"
        x.write_text(json.dumps(L3))
        rc, out, err = self.main("--exam", str(x), "--lineage", "3", "--used-out", str(self.tmp / "u.json"),
                                 "--deadline-s", "0.000001")
        self.assertEqual(rc, 3)
        self.assertIn("out of time", err)
        self.assertFalse((self.tmp / "u.json").exists())

    def test_exam_and_lineage_still_required_without_warm_cache(self):
        rc, _, err = self.main("--lineage", "3")
        self.assertEqual(rc, 2)
        self.assertIn("required", err)


if __name__ == "__main__":
    unittest.main()
