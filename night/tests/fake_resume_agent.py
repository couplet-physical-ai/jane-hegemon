"""A stand-in for `phi -p` as Jane for the night.resume_once tests (test_resume_once.py).

FAKE_PLAN = JSON list of parts; part 1 is the first launch, part 2 a launch with `--continue` (the resumed session).
Each part: {"wins": W, "losses": L, "rehearse": N (rehearsals with --all, default 1), "slow": bool (mark the library SLOW
and rehearse once more, waiting on it until the night stops the agent), "rc": exit code}. The rig in the test reads
WINS / LOSSES / SLOW from lib/library/r2.py. Every launch appends {argv_continue, stdin, part} to <home>/launches.jsonl.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

work, home = Path(os.environ["NIGHT_WORK"]), Path(os.environ["NIGHT_HOME"])
resumed = "--continue" in sys.argv[1:]
stdin = sys.stdin.read()
plan = json.loads(os.environ["FAKE_PLAN"])
log = home / "launches.jsonl"
n_before = len(log.read_text().splitlines()) if log.exists() else 0
part = plan[min(n_before, len(plan) - 1)]
with open(log, "a") as f:
    f.write(json.dumps({"continue": resumed, "stdin": stdin, "n": n_before + 1}) + "\n")
lib = work / "lib" / "library"


def write_lib(w: int, l: int, slow: bool = False) -> None:
    (lib / "r2.py").write_text("from .r1 import R1\n\n\nclass R2(R1):\n    version = 'r2'\n\n\n"
                               f"WINS = {w}\nLOSSES = {l}\n" + ("SLOW = True\n" if slow else "") +
                               "\n\ndef make(sup):\n    return R2(sup)\n")
    (lib / "test_r2.py").write_text("import unittest\nfrom library import r2\n\n\nclass T(unittest.TestCase):\n"
                                    "    def test_version(self):\n        self.assertEqual(r2.make(None).version, 'r2')\n")


client = [sys.executable, str(work / "bin" / "rehearse"), "--all"]
write_lib(part.get("wins", 0), part.get("losses", 0))
out = ""
for _ in range(int(part.get("rehearse", 1))):
    r = subprocess.run([*client, "--wait-min", "5"], capture_output=True, text=True, timeout=600)
    out += r.stdout + r.stderr
with open(work / "night-report.md", "a") as f:
    f.write(f"# part {n_before + 1}\n\n{out}\n")
print(json.dumps({"type": "message_end", "message": {"role": "assistant", "usage": {
    "input": 10, "output": 5, "cacheRead": 0, "cacheWrite": 0, "cost": {"total": 0.5}}}}), flush=True)
if part.get("slow"):
    write_lib(part.get("wins", 0), part.get("losses", 0), slow=True)
    r = subprocess.run([*client, "--wait-min", "60"], capture_output=True, text=True, timeout=3600)
    (work / "late.txt").write_text(r.stdout + r.stderr)   # only if the night never stopped us
sys.exit(int(part.get("rc", 0)))
