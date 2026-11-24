"""D109 rule 2 (lineage 10+): the conformance rows of the exam key `lane_boot: "paused"` (stage/conformance.py calls
these only with the key; a lineage without it reports exactly as before).

The key asks every lane of the lineage to boot its Isaac server paused: stage/round.py exam_job_keys puts `lane_boot` on
the job, stage/lanes.py launch_script exports LAB_BOOT in lane.sh, and the lab's learning/eval/batch.py boot_args turns
it into `--mode paused` on the serve command (lab commit ff45e74 and descendants; an older lab tree ignores LAB_BOOT,
which is what the lab-tree rows catch). The episode then records `lane_boot` and `boot_steps` (physics steps before its
pause: 0 when paused) in result.json, which stage/lanes.py build_row checks per cell and stage/round.py boot_check per arm.

Rows:
- host: the round's job key; the compiled job's key; the host lab tree of the exam's lab_commit has the flag;
- box (live, repaired like the other state rows): the box's lab tree has the flag; every running server whose process
  environment says LAB_BOOT=paused was started with `--mode paused`;
- box (history): this lineage's lanes since the baseline exported LAB_BOOT=paused in lane.sh, and their episodes'
  result.json say lane_boot "paused" with boot_steps 0.
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import os
from pathlib import Path

LAB_ROOT = Path(os.environ.get("JH_LAB_ROOT", "/data/jane-hegemon/lab"))
FLAG = "def boot_args("   # learning/eval/batch.py: the lab tree understands LAB_BOOT
KEY_TREE = "lab tree boot flag (learning/eval/batch.py boot_args)"
KEY_SERVERS = "running servers' boot (LAB_BOOT -> --mode)"
KEY_LANES = "lineage lanes' boot (lane.sh LAB_BOOT)"
KEY_EPISODES = "lineage episodes' boot (result.json lane_boot, boot_steps)"
STATE_KEYS = (KEY_TREE, KEY_SERVERS)
BOX_TIMEOUT_S = 120


def expected(exam: dict) -> dict:
    """{"lane_boot": ...} only with the key (stage.round.exam_lane_boot fails closed on an unknown value)."""
    from stage import round as R  # noqa: PLC0415
    v = R.exam_lane_boot(exam)
    return {"lane_boot": v} if v else {}


def lab_has_flag(lab_dir: Path) -> bool:
    try:
        return FLAG in (Path(lab_dir) / "learning/eval/batch.py").read_text()
    except OSError:
        return False


def host_checks(exp: dict) -> list[tuple]:
    """(name, want, fn) host rows, only with the key."""
    want = exp.get("lane_boot")
    if not want:
        return []
    from stage import round as R  # noqa: PLC0415
    lab = exp.get("lab_commit") or ""
    return [("round job lane_boot (stage.round.exam_job_keys)", want, lambda: R.exam_job_keys(R.EXAM).get("lane_boot")),
            (f"lab tree boot flag (host {LAB_ROOT}/{lab}: learning/eval/batch.py boot_args)", True,
             lambda: lab_has_flag(LAB_ROOT / lab))]


def compiled_rows(exp: dict, dev) -> list[tuple]:
    """The compiled dev job carries the key (stage/conformance.py compiled_checks' job), only with the key."""
    if not exp.get("lane_boot"):
        return []
    return [("compiled job lane_boot", exp["lane_boot"], lambda: dev().get("lane_boot"))]


BOOT_PY = r'''
import json, os, glob, re, sys
P = json.loads(sys.argv[1])
H = os.path.expanduser("~")
out = {"tree_flag": None, "servers": {}, "lanes": {}, "episodes": {}, "errors": []}
def bump(d, k):
    d[k] = d.get(k, 0) + 1
try:
    out["tree_flag"] = "def boot_args(" in open(H + "/jh/lab/%s/learning/eval/batch.py" % P["lab"]).read()
except Exception as e:
    out["errors"].append("lab tree: %r" % e)
for d in glob.glob("/proc/[0-9]*/cmdline"):
    try:
        cmd = open(d, "rb").read().split(b"\0")
        if not any(c.endswith(b"serve_eval.py") for c in cmd):
            continue
        env = dict(x.split(b"=", 1) for x in open(d.replace("cmdline", "environ"), "rb").read().split(b"\0") if b"=" in x)
        asked = (env.get(b"LAB_BOOT") or b"").decode() or "unset"
        mode = cmd[cmd.index(b"--mode") + 1].decode() if b"--mode" in cmd else "default"
        bump(out["servers"], "LAB_BOOT=%s --mode %s" % (asked, mode))
    except Exception:
        pass
for plan in glob.glob(H + "/jh/runs/*/*/plan.json"):
    try:
        if os.path.getmtime(plan) < P["since"]:
            continue
        eps = json.load(open(plan)).get("episodes") or []
        if not any(P["marker"] in json.dumps(e.get("jh") or {}) for e in eps):
            continue
        sh = open(os.path.join(os.path.dirname(plan), "lane.sh")).read()
        vals = re.findall(r"export LAB_BOOT=(\S*)", sh)
        bump(out["lanes"], vals[-1] if vals else "unset")
        for res in glob.glob(os.path.join(os.path.dirname(plan), "**", "result.json"), recursive=True):
            try:
                r = json.load(open(res))
            except Exception:
                continue
            bump(out["episodes"], "%s steps=%s" % (r.get("lane_boot") or "unset", r.get("boot_steps")))
    except Exception as e:
        out["errors"].append("%s: %r" % (plan[-60:], e))
print("BOOTCONF " + json.dumps(out))
'''


def probe(b: dict, params: dict) -> dict:
    from stage import box as B  # noqa: PLC0415
    bx = B.Box(id=b["id"], ip=b.get("ip") or b.get("public_ip") or b.get("private_ip") or "", name=b.get("name") or "",
               region=b.get("region") or "")
    p = {k: params[k] for k in ("lab", "since", "marker")}
    script = "timeout 100 python3 - " + json.dumps(json.dumps(p)) + " <<'PYEOF'\n" + BOOT_PY + "\nPYEOF\n"
    try:
        rc, out, err = B.bash(bx, script, BOX_TIMEOUT_S)
    except Exception as e:  # noqa: BLE001
        return {"box": bx.name, "unreachable": f"{e!r}"[:200]}
    line = next((x for x in out.splitlines() if x.startswith("BOOTCONF ")), None)
    if rc != 0 or line is None:
        return {"box": bx.name, "unreachable": f"rc {rc}: {(err or out)[-200:]}"}
    return {"box": bx.name, **json.loads(line[len("BOOTCONF "):])}


def box_rows_one(rep: dict, exp: dict) -> list[dict]:
    want = exp["lane_boot"]
    name = rep["box"]
    rows: list[dict] = []

    def row(key, w, have, ok) -> None:
        rows.append({"where": name, "key": key, "want": w, "have": have, "ok": bool(ok)})

    if rep.get("unreachable"):
        rows.append({"where": name, "key": "probe (lane boot)", "want": "reachable", "have": rep["unreachable"], "ok": None})
        return rows
    row(KEY_TREE, True, rep.get("tree_flag"), rep.get("tree_flag") is True)
    srv = rep.get("servers") or {}
    bad = {k: v for k, v in srv.items() if k.startswith(f"LAB_BOOT={want} ") and not k.endswith(f"--mode {want}")}
    row(KEY_SERVERS, f"LAB_BOOT={want} -> --mode {want}", srv, not bad)
    if rep.get("lanes"):
        row(KEY_LANES, {want: sum(rep["lanes"].values())}, rep["lanes"], set(rep["lanes"]) == {want})
    if rep.get("episodes"):
        row(KEY_EPISODES, f"{want} steps=0", rep["episodes"], set(rep["episodes"]) == {f"{want} steps=0"})
    return rows


def box_rows(boxes: list[dict], exp: dict, params: dict) -> list[dict]:
    """One bounded ssh probe per box (beside stage/conformance.py's), only with the key."""
    if not exp.get("lane_boot") or not boxes:
        return []
    with cf.ThreadPoolExecutor(max(1, min(12, len(boxes)))) as ex:
        reps = list(ex.map(lambda b: probe(b, params), boxes))
    rows: list[dict] = []
    for r in reps:
        rows += box_rows_one(r, exp)
    return rows
