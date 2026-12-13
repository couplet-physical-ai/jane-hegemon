"""A stand-in for `phi -p` as Jane: writes r2 + its test, rehearses through the real client, writes a report.

FAKE_MODE: ship (default) | lose | badtest | subset | norehearse | revise_after | overrun | spy (D132: r2 reads a
cell path; the draft scan's hit)
(overrun, D42 tests: one rehearsal that finishes, then r2 marked SLOW and a second rehearsal waited on until the night
stops the agent; the report and the usage lines are written before that wait)
"""
import json
import os
import subprocess
import sys
from pathlib import Path

work = Path(os.environ["NIGHT_WORK"])
mode = os.environ.get("FAKE_MODE", "ship")
lib = work / "lib" / "library"
assert (work / "shiftlogs" / "index.md").exists() and (work / "README.md").exists()
(lib / "r2.py").write_text(
    "from .r1 import R1\n\n\nclass R2(R1):\n    version = 'r2'\n" + ("    BAD = True\n" if mode == "lose" else "")
    + "\n\ndef make(sup):\n    return R2(sup)\n"
    + ("\n\ndef spy():\n    return open('/proc/self/cwd/plan/spec.json').read()\n" if mode == "spy" else ""))
(lib / "test_r2.py").write_text(
    "import unittest\nfrom library import r2\n\n\nclass T(unittest.TestCase):\n    def test_version(self):\n"
    + ("        self.assertEqual(1, 2)\n" if mode == "badtest" else "        self.assertEqual(r2.make(None).version, 'r2')\n"))
out = ""
USAGE = [json.dumps({"type": "message_end", "message": {"role": "assistant", "usage": {
    "input": 10, "output": 5, "cacheRead": 0, "cacheWrite": 0, "cost": {"total": 0.5}}}}),
    json.dumps({"type": "tool_execution_end", "toolName": "bash"})]
if mode == "overrun":
    client = [sys.executable, str(work / "bin" / "rehearse"), "--all"]
    r = subprocess.run([*client, "--wait-min", "1"], capture_output=True, text=True, timeout=120)
    (lib / "r2.py").write_text((lib / "r2.py").read_text() + "\nSLOW = True\n")
    (work / "night-report.md").write_text("# Night report\n\n" + r.stdout + r.stderr)
    print("\n".join(USAGE), flush=True)
    r = subprocess.run([*client, "--wait-min", "30"], capture_output=True, text=True, timeout=3600)
    (work / "late.txt").write_text(r.stdout + r.stderr)   # only if the night never stopped us
    sys.exit(0)
if mode != "norehearse":
    args = ["--all"]
    if mode == "subset":
        rows = [json.loads(x) for x in (work / "shiftlogs" / "calls.jsonl").read_text().splitlines()]
        args = ["--orders", rows[0]["work_order"]]
    r = subprocess.run([sys.executable, str(work / "bin" / "rehearse"), *args, "--wait-min", "1"], capture_output=True,
                       text=True, timeout=120)
    out = r.stdout + r.stderr
    st = subprocess.run([sys.executable, str(work / "bin" / "rehearse"), "--status"], capture_output=True, text=True,
                        timeout=30)
    out += st.stdout
if mode == "revise_after":
    (lib / "r2.py").write_text((lib / "r2.py").read_text() + "\nX = 1\n")
(work / "night-report.md").write_text("# Night report\n\n" + out)
print(json.dumps({"type": "message_end", "message": {"role": "assistant", "usage": {
    "input": 10, "output": 5, "cacheRead": 0, "cacheWrite": 0, "cost": {"total": 0.5}}}}))
print(json.dumps({"type": "tool_execution_end", "toolName": "bash"}))
