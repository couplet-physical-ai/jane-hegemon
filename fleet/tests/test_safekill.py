"""Signal hygiene in the fleet's box-side scripts (fleet/health.py STOP_LANES and PROBE), run locally against a temp
HOME behind the kill-guard prelude (stage/testguard.py): pid files holding '0', '-1', '1' or the script's own pid
(= its process group) are never signalled, a bystander `sleep` in the script's own group survives, and a valid
lane is still stopped."""
import json
import os
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path

from fleet import health
from stage import safekill, testguard

BAD = ("0", "-1", "1", "SELF")


class StopLanesHygiene(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="jh-fleet-safekill-")
        self.selfpid = os.path.join(self.home, "selfpid")
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                safekill.safe_killpg(p.pid, signal.SIGKILL)
                p.wait(timeout=10)

    def pidfile(self, path: Path, v: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        if v == "SELF":   # the script's own pid, written by the wrapper before it execs python
            os.symlink(self.selfpid, path)
        else:
            path.write_text(v + "\n")

    def test_stop_lanes_signals_nothing_dangerous(self):
        lanes_dir, jobs = Path(self.home, "jane-lanes"), Path(self.home, ".jane-hegemon/jobs")
        for i, v in enumerate(BAD):
            self.pidfile(lanes_dir / f"bad{i}" / "pid", v)
            self.pidfile(jobs / f"bad{i}.pid", v)
        good = subprocess.Popen(["bash", "-c", "sleep 120 & wait"], start_new_session=True, stdin=subprocess.DEVNULL)
        self.procs.append(good)
        self.pidfile(lanes_dir / "good" / "pid", str(good.pid))
        by = os.path.join(self.home, "bystander")
        r = testguard.run_box_script(health.STOP_LANES, self.home, ["all"], selfpid_file=self.selfpid,
                                     bystander_file=by)
        bpid = int(Path(by).read_text())
        try:
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("KILLGUARD", r.stderr)
            res = {x["lane"]: x["result"] for x in health._marked(r.stdout, "LANES_STOPPED")}
            self.assertEqual(res["good"], "stopped")
            for i in range(len(BAD)):
                for name in (f"bad{i}", f"job:bad{i}"):
                    self.assertTrue(res[name].startswith("refused"), (name, res[name]))
            good.wait(timeout=10)
            self.assertTrue(safekill.alive(bpid))       # the script's own process group was never signalled
        finally:
            safekill.safe_kill(bpid, signal.SIGKILL)

    def test_probe_reads_bad_pids_as_none(self):
        for i, v in enumerate(BAD[:3]):
            self.pidfile(Path(self.home, "jane-lanes", f"bad{i}", "pid"), v)
        r = testguard.run_box_script(health.PROBE, self.home)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("KILLGUARD", r.stderr)
        p = health._finish_probe(r.stdout)
        for ln in p["lanes"]:
            self.assertIsNone(ln["pid"], ln)


if __name__ == "__main__":
    unittest.main()
