"""A stand-in for `phi -p` as Jane on a lineage-4 night with the GPU machine (exam night.gpu_train, D53): writes a
training job that reads the shift logs and writes a small checkpoint, runs it through the real `train` client, copies
the checkpoint into lib/models/, writes r2 + its test that load it, rehearses, writes a report.

FAKE_GPU: train (default) | leak (plants a picture that is not a frame of the morning in lib/models first) |
          notrain (never calls train) | big (a checkpoint over the library size cap)
"""
import json
import os
import subprocess
import sys
from pathlib import Path

work = Path(os.environ["NIGHT_WORK"])
mode = os.environ.get("FAKE_GPU", "train")
lib = work / "lib"
assert (work / "bin" / "train").exists(), "no train client"
assert "## GPU machine" in (work / "README.md").read_text()
job = work / "jobs" / "head"
job.mkdir(parents=True, exist_ok=True)
(job / "train.py").write_text('''import hashlib, json, os
from pathlib import Path
sl = Path("../../shiftlogs")
rows = [json.loads(x) for x in (sl / "calls.jsonl").read_text().splitlines() if x.strip()]
frames = sorted(sl.glob("WO-*/frames/*.jpg"))
h = hashlib.sha256(b"".join(f.read_bytes() for f in frames)).hexdigest()
os.makedirs("out", exist_ok=True)
Path("out/head.pt").write_bytes(b"\\x80\\x02fake-weights" + h.encode())
Path("out/metrics.json").write_text(json.dumps({"rows": len(rows), "frames": len(frames), "lib": sorted(os.listdir("../../lib"))}))
Path("../../shiftlogs/x.txt").write_text("try") if os.environ.get("TRY_WRITE") else None
print("trained on", len(frames), "frames")
''')
if mode == "leak":
    (lib / "models").mkdir(exist_ok=True)
    (lib / "models" / "template.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"not-a-morning-frame" * 10)
out = ""
if mode != "notrain":
    r = subprocess.run([sys.executable, str(work / "bin" / "train"), "--dir", str(job), "--wait-min", "1"],
                       capture_output=True, text=True, timeout=120, cwd=str(work))
    out += r.stdout + r.stderr
    st = subprocess.run([sys.executable, str(work / "bin" / "train"), "--status"], capture_output=True, text=True,
                        timeout=30)
    out += st.stdout
ck = job / "out" / "head.pt"
(lib / "models").mkdir(exist_ok=True)
if ck.exists():
    (lib / "models" / "head_r2.pt").write_bytes(ck.read_bytes())
if mode == "big":
    (lib / "models" / "big_r2.bin").write_bytes(b"\0" * 3_000_000)
(lib / "library" / "r2.py").write_text(
    "from pathlib import Path\nfrom .r1 import R1\n\nHEAD = Path(__file__).resolve().parents[1] / 'models' / 'head_r2.pt'\n\n\n"
    "class R2(R1):\n    version = 'r2'\n\n\ndef make(sup):\n    return R2(sup)\n")
(lib / "library" / "test_r2.py").write_text(
    "import unittest\nfrom library import r2\n\n\nclass T(unittest.TestCase):\n    def test_version(self):\n"
    "        self.assertEqual(r2.make(None).version, 'r2')\n")
r = subprocess.run([sys.executable, str(work / "bin" / "rehearse"), "--all", "--wait-min", "1"], capture_output=True,
                   text=True, timeout=120)
out += r.stdout + r.stderr
(work / "night-report.md").write_text("# Night report\n\n" + out)
print(json.dumps({"type": "message_end", "message": {"role": "assistant", "usage": {
    "input": 10, "output": 5, "cacheRead": 0, "cacheWrite": 0, "cost": {"total": 0.5}}}}))
print(json.dumps({"type": "tool_execution_end", "toolName": "bash"}))
