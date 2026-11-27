"""G1 (diag/gate-cache.md): the code gate's build cache is kept for the next offer only when the offer was accepted
(its gate and its draft scan passed); after a failed gate, a scan refusal or a rig error the next gate starts from
the lab's read-only warm base. Without a reset callable the gate behaves as before."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from night import jlbuild as JL
from night.spool import RehearsalService

KEY = {"lang": "rust", "toolchain": "1.99.0", "target": "x86_64-unknown-linux-gnu", "glibc": "2.28", "abi3": "py310",
       "py_crate": "jl-py", "clippy": "max-1", "replay_p95_ms": 50.0, "build_max_min": 10.0,
       "lab_crates": ["jl-gpu", "jl-py"]}
MANIFEST = {"sha256": "0" * 64, "bytes": 1, "module": "jane_lib", "glibc_max_needed": None, "gates": {"replay": {}}}


def verdict(ok: bool, failed: str | None = None) -> dict:
    return {"ok": ok, "failed": failed, "text": "" if ok else f"{failed}: planted", "module": "jane_lib",
            "steps": [{"step": "build", "rc": 0 if ok else 101, "ok": ok, "wall_s": 9.0}], "sources_sha256": "s"}


class Gate:
    """A CodeGate whose run_gate answers from a list, with a counting reset."""

    def __init__(self, reset: bool = True, reset_fails: int = 0):
        self.resets, self.answers, self.ran = 0, [], []
        self.reset_fails = reset_fails

        def do_reset():
            if self.reset_fails:
                self.reset_fails -= 1
                raise OSError("the base could not be copied")
            self.resets += 1
        self.cg = JL.CodeGate(key=KEY, box_for=lambda n: None, reset=do_reset if reset else None, log=lambda m: None)

    def __call__(self, n: int) -> dict:
        def run_gate(snap, box, key, **kw):
            self.ran.append(n)
            return self.answers.pop(0)
        with mock.patch.object(JL, "run_gate", side_effect=run_gate), \
                mock.patch.object(JL, "install_artifact", return_value=MANIFEST):
            return self.cg(Path("/nonexistent"), n)


class CodeGateCache(unittest.TestCase):
    def test_failed_gate_resets_before_the_next(self):
        g = Gate()
        g.answers = [verdict(False, "build"), verdict(True)]
        self.assertFalse(g(1)["ok"])
        self.assertEqual(g.resets, 0)          # the night's first gate: the cache is the night's fresh one
        self.assertTrue(g(1)["ok"])
        self.assertEqual(g.resets, 1)          # offer A's writes are gone before offer B builds
        self.assertIsNone(g.cg.runs[0]["cache_reset_s"])
        self.assertIsInstance(g.cg.runs[1]["cache_reset_s"], float)

    def test_passed_but_not_accepted_resets(self):
        g = Gate()   # the gate passed, the draft scan refused (no accepted call): nothing of it is built on
        g.answers = [verdict(True), verdict(True)]
        g(1)
        g(2)
        self.assertEqual(g.resets, 1)

    def test_accepted_keeps_the_warm_cache(self):
        g = Gate()
        g.answers = [verdict(True), verdict(True), verdict(True)]
        g(1)
        g.cg.accepted(1)
        g(2)
        g.cg.accepted(2)
        g(3)
        self.assertEqual(g.resets, 0)

    def test_accepted_only_for_the_last_passing_offer(self):
        g = Gate()
        g.answers = [verdict(False, "test"), verdict(True)]
        g(1)
        g.cg.accepted(1)   # a failed gate can never be accepted
        self.assertFalse(g.cg.clean)
        g(2)
        self.assertEqual(g.resets, 1)
        g.cg.accepted(1)   # not the last run's number
        self.assertFalse(g.cg.clean)

    def test_reset_failure_is_a_rig_error_and_no_build(self):
        g = Gate(reset_fails=1)
        g.answers = [verdict(False, "clippy"), verdict(True)]
        g(1)
        r = g(2)
        self.assertFalse(r["ok"])
        self.assertIn("OSError", r["error"])
        self.assertEqual(g.ran, [1])           # the offer was not built on the unreset cache
        r = g(3)
        self.assertTrue(r["ok"])
        self.assertEqual(g.resets, 1)

    def test_refused_before_any_command_keeps_the_cache(self):
        g = Gate()   # lineage 11's one failed gate: style, refused before the gate ran anything
        style = {**verdict(False, "style"), "steps": [{"step": "style", "rc": 1, "ok": False, "wall_s": 0.0}]}
        g.answers = [verdict(True), style, verdict(True)]
        g(1)
        g.cg.accepted(1)
        g(2)
        g(2)
        g.cg.accepted(2)
        self.assertEqual(g.resets, 0)
        ran = {**verdict(False, "build"), "steps": [{"step": "metadata", "rc": 0, "ok": True, "wall_s": 0.2}]}
        g.answers = [ran, verdict(True)]
        g(3)
        g(3)
        self.assertEqual(g.resets, 1)   # a command ran in the gate's sandbox: the next gate starts from the base

    def test_a_gate_call_that_raised_is_never_accepted_through_an_earlier_offer(self):
        # review (diag/gate-cache-review.md F1): offer 1 passed its gate and is in its draft scan (rehearsals run on
        # their own threads); offer 2's gate ran its commands (cache written) and then raised out of the gate (an
        # install that failed: no run row). Offer 1's accepted(1) must not mark the cache clean: offer 2 was never
        # accepted, so offer 3 starts from the base.
        g = Gate()
        g.answers = [verdict(True), verdict(True), verdict(True)]
        g(1)
        with mock.patch.object(JL, "run_gate", side_effect=lambda *a, **k: g.answers.pop(0)), \
                mock.patch.object(JL, "install_artifact", side_effect=FileNotFoundError("the built module")):
            with self.assertRaises(FileNotFoundError):
                g.cg(Path("/nonexistent"), 2)
        self.assertEqual(g.cg.runs[-1]["n"], 1)   # no row for the call that raised
        g.cg.accepted(1)
        self.assertFalse(g.cg.clean)
        g(3)
        self.assertEqual(g.resets, 2)            # before offer 2 (offer 1 not yet accepted) and before offer 3

    def test_without_reset_the_gate_is_as_before(self):
        g = Gate(reset=False)
        g.answers = [verdict(False, "build"), verdict(True), verdict(True)]
        g(1)
        g(2)
        g(3)
        self.assertEqual(g.ran, [1, 2, 3])
        self.assertNotIn("cache_reset_s", g.cg.runs[0])
        self.assertTrue(g.cg.clean)


class SpoolAccepts(unittest.TestCase):
    """The rehearsal service calls accepted(n) only when the gate passed and the draft scan (if any) passed."""

    def run_offer(self, gate_ok: bool, scan_ok: bool | None) -> list:
        tmp = Path(tempfile.mkdtemp(prefix="jh-gc-"))
        try:
            lib = tmp / "work" / "lib"
            (lib / "library").mkdir(parents=True)
            (lib / "library" / "r1.py").write_text("x = 1\n")
            spool = tmp / "spool"
            (spool / "req").mkdir(parents=True)
            calls = []

            class G:
                def __call__(self, snap, n):
                    return {"ok": gate_ok, "gate": None if gate_ok else "build", "text": "x"}

                def accepted(self, n):
                    calls.append(n)

            def fn(cells, lib_dir, base_dir, **kw):
                return {"new": [{**c, "valid": True, "success": True} for c in cells],
                        "old": [{**c, "valid": True, "success": False} for c in cells]}
            orders = {f"WO-{1000 + i}": {"scenario": "P4a/nominal/reg", "seed": 940116 + i, "rep": 0} for i in range(2)}
            kw = {}
            if scan_ok is not None:
                kw["draft_scan"] = lambda snap, tag: {"ok": scan_ok, "reason": None if scan_ok else "scan: hit"}
            svc = RehearsalService(spool=spool, orders=orders, rehearse_fn=fn, baseline_pkg=lib,
                                   snap_root=tmp / "snaps", copy_in=lambda s, d: shutil.copytree(s, d),
                                   max_rehearsals=2, work_inside=str(tmp / "work"), code_gate=G(), **kw)
            svc._handle("a", {"library": f"{tmp}/work/lib", "orders": "all"})
            json.loads((spool / "resp" / "a.json").read_text())
            return calls
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_gate_and_scan_pass(self):
        self.assertEqual(self.run_offer(True, True), [1])

    def test_no_draft_scan(self):
        self.assertEqual(self.run_offer(True, None), [1])

    def test_scan_refused(self):
        self.assertEqual(self.run_offer(True, False), [])

    def test_gate_failed(self):
        self.assertEqual(self.run_offer(False, True), [])


class RemoteReset(unittest.TestCase):
    def test_reset_cache_remakes_it_on_the_box_from_the_warm_base(self):
        from night import remote as R
        tmp = Path(tempfile.mkdtemp(prefix="jh-gc-"))
        try:
            (tmp / "rt" / "warm").mkdir(parents=True)
            g = object.__new__(R.RemoteGate)
            g.iso, g.host_rust, g.host_cache = mock.Mock(), tmp / "rt", tmp / "n-1" / "gate" / "cache"
            g.reset_cache()
            g.iso.prepare_cache.assert_called_once_with(g.host_cache, tmp / "rt" / "warm", owner="jane:jane")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
