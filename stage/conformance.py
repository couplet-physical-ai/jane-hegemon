"""Exam conformance (overseer, Nov 19): what this lineage's processes and its boxes ACTUALLY run, key by key, against
the lineage exam file. Lineage 4 ran three generations' worth of lanes on lab cb81121 although its exam pins cce64b7:
the frozen stage/exam.py reads `lab_commit` from pack/exam.json (lineage 1's), and nothing compared the box with the
exam because the host side looked right. This module is that comparison.

Two halves:
- host: every reader of an exam key in this process, called as the round calls it (stage.exam.lab_commit, the round's
  EXAM, stage.box install keys, veil.logs reflex key, the night runtime's lab, night.run / night.jlbuild exam readers,
  the round's job keys), each against the value in the lineage exam file (JH_EXAM);
- boxes: one bounded ssh probe per ready box of the lineage's campaign. Effective values come from what the box ran:
  READY.json, the lab tree's REVISION.json, the cwd of running episodes, and the lane scripts and plans of THIS
  lineage's lanes since the baseline (lane.sh: lab dir and bundle on PYTHONPATH; plan.json: hooks, lab dressing and
  lighting, camera model, kit restore/dressing and task.json sha, VLA recording), plus the dressing layer id computed
  in the box's own bundle.

`gate()` (stage/round.py, at a generation's first round, lineage 4+ via JH_CONFORMANCE=1 from scripts/lineage.sh) runs
it once per generation: runs/<lineage>/conformance/gen-<g>.json, one `exam-conformance` event, and on any mismatch
runs/<lineage>/CONFORMANCE-FAILED + a RuntimeError (the round fails closed; scripts/lineages.py holds the lineage
instead of crash-restarting it until an operator fixes the apparatus, records it in the change-ledger and deletes the
file). An unreachable box is a warning, never a pass for that box. Lanes that ran before an operator's recorded
correction are excluded by runs/<lineage>/conformance/baseline.json {"since": ISO, "why": ...}.

CLI: python3 -m stage.conformance --run /data/jane-hegemon/runs/lineage-4 [--tag manual] [--no-boxes] -> exit 2 on a
mismatch. Read-only everywhere except the run dir's conformance/ files (and CONFORMANCE-FAILED from gate()).
"""
from __future__ import annotations

import argparse
import calendar
import concurrent.futures as cf
import fcntl
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FLEET_STATUS = Path(os.environ.get("JH_FLEET_STATUS", "/data/jane-hegemon/fleet/status.json"))
BOX_TIMEOUT_S = 120
WINDOW_S = 12 * 3600          # lanes considered when no baseline is newer
FAILED = "CONFORMANCE-FAILED"


def iso(t: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if t is None else t))


def parse_iso(s: str) -> float:
    return float(calendar.timegm(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")))


def lineage_of(run: Path) -> int | None:
    m = re.fullmatch(r"lineage-(\d+)", Path(run).name)
    return int(m.group(1)) if m else None


def load_exam(path: str | os.PathLike | None = None) -> tuple[Path, dict]:
    p = Path(path or os.environ.get("JH_EXAM") or REPO / "pack" / "exam.json")
    return p, json.loads(p.read_text())


# --------------------------------------------------------------------------------------------- expected values
def expected(exam: dict) -> dict:
    """The box-relevant exam keys, as values the probes report. Absent keys are expected absent (None)."""
    from stage import round as R  # noqa: PLC0415 - reads JH_EXAM at import; its helpers are pure functions of `exam`
    night = exam.get("night") or {}
    vla = exam.get("vla") or {}
    base = R.LIBERR_HOOK if R.exam_library_rust(exam) else (
        R.REPEAT_HOOK if "repeat_family" in (exam.get("escalation_triggers") or ()) or
        R.exam_camera_model(exam) == "usb-v2" else "floor.hook:make_hook")
    hooks = {base} | ({"floor.vla:make_hook"} if vla else set()) | ({"floor.vlm:make_hook"} if exam.get("vlm") else set())
    rec = vla.get("record") or {}
    return {
        "lab_commit": str(exam.get("lab_commit") or ""),
        "hooks_allowed": sorted(hooks),
        "lab_dressing": R.exam_lab_dressing(exam),
        "lab_lighting": R.exam_lab_lighting(exam),
        "camera_model": R.exam_camera_model(exam),
        "kit_restore_branch": bool(R.exam_kit_restore(exam)),
        "kit_dressing": R.exam_kit_dressing(exam),
        "vla_record": {"hz": rec.get("hz"), "px": rec.get("px")} if rec.get("train_cells") else None,
        "blowup": exam.get("blowup"),
        "backend": exam.get("backend", "isaac"),
        "reflex_key": (exam.get("veil") or {}).get("reflex_key"),
        "night_library": night.get("library"),
        "night_gpu_train": night.get("gpu_train"),
    }


def task_json_shas(exam: dict) -> dict:
    """{TID: sha256 of tasks/<TID>/task.json in this checkout} for every first-time and graduated task of the exam."""
    out = {}
    for blk in ("first_time", "graduated"):
        for tid in ((exam.get(blk) or {}).get("tasks") or {}):
            p = REPO / "tasks" / tid / "task.json"
            if p.exists():
                out[tid] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


# --------------------------------------------------------------------------------------------- host half
def host_checks(exam_path: Path, exam: dict, run: Path | None = None) -> list[dict]:
    """Each in-process reader of an exam key against the exam file. Never raises: a reader that fails is a mismatch."""
    exp = expected(exam)
    out: list[dict] = []

    def chk(key: str, want, fn) -> None:
        try:
            have = fn()
        except Exception as e:  # noqa: BLE001 - a reader that cannot answer is not conformant
            have = f"error: {e!r}"[:300]
        out.append({"where": "host", "key": key, "want": want, "have": have, "ok": have == want})

    n = lineage_of(run) if run else None
    if n is not None:   # JH_EXAM is this lineage's exam file (by content: the live checkout or a worktree)
        lin = REPO / "pack" / "exams" / f"lineage-{n}.json"
        lin = lin if lin.exists() else REPO / "pack" / "exam.json"
        sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]  # noqa: E731
        chk(f"JH_EXAM is {lin.name}", sha(lin),
            lambda: sha(os.environ["JH_EXAM"]) if os.environ.get("JH_EXAM") else "JH_EXAM unset")
    from stage import exam as X  # noqa: PLC0415
    chk("lab_commit (stage.exam.lab_commit, frozen)", exp["lab_commit"], X.lab_commit)
    from stage import round as R  # noqa: PLC0415
    chk("round EXAM is the exam file", True, lambda: R.EXAM == exam)
    chk("round job lab_commit", exp["lab_commit"], lambda: str(R.EXAM.get("lab_commit") or X.lab_commit()))
    chk("round job blowup", exp["blowup"], lambda: R.exam_job_keys(R.EXAM).get("blowup", R.EXAM.get("blowup")))
    chk("round job backend", exp["backend"], lambda: R.EXAM.get("backend", "isaac"))
    from stage import box as B  # noqa: PLC0415
    from night import jlbuild as JL  # noqa: PLC0415
    want_lib = JL.check_key(exp["night_library"]) if exp["night_library"] else None
    chk("night.library (stage.box install)", want_lib, B.library_key)
    chk("night.gpu_train (stage.box install)", exp["night_gpu_train"], B.gpu_train_key)
    chk("night.library (night.jlbuild)", JL.check_key(exp["night_library"] or {}), lambda: JL._exam_key(None))
    from night import run as NR  # noqa: PLC0415
    chk("night exam (night.run.exam_file)", True, lambda: NR.exam_file() == exam)
    from night import sandbox as SB  # noqa: PLC0415
    chk("night runtime lab_commit (night.sandbox)", exp["lab_commit"] or "HEAD",
        lambda: SB.RuntimeSources.from_settings(None).lab_commit)
    chk("night runtime lab (night.sandbox.runtime_key: what the next night stages)", True,
        lambda: SB.runtime_key(SB.RuntimeSources.from_settings(None))[1]["lab_commit"].startswith(exp["lab_commit"] or "~"))
    from veil import logs as VL  # noqa: PLC0415
    chk("veil.reflex_key (veil.logs)", exp["reflex_key"], VL.exam_reflex_key)
    return out


# --------------------------------------------------------------------------------------------- run artifacts
def run_checks(run: Path, exam: dict, since: float) -> list[dict]:
    """What this lineage's nights actually used (since the baseline): the station frames set (night.frames_extra), the
    staged night runtime's lab (lab_commit), the rehearsal repeats (night.rerun_discordant)."""
    exp_lab = str(exam.get("lab_commit") or "")
    night = exam.get("night") or {}
    sets, labs, repeats = {}, {}, {}
    for rd in sorted((run / "rounds").glob("*")) if (run / "rounds").is_dir() else []:
        if ".void" in rd.name:
            continue
        st = rd / "night" / "stations.json"
        if st.exists() and st.stat().st_mtime >= since:
            try:
                k = json.loads(st.read_text()).get("set")
            except ValueError:
                k = "unreadable"
            sets[k] = sets.get(k, 0) + 1
        lg = rd / "round.log"
        if not lg.exists() or lg.stat().st_mtime < since:
            continue
        for line in lg.read_text(errors="replace").splitlines():
            try:
                t = parse_iso(line[:20])
            except (ValueError, IndexError):
                continue
            if t < since:
                continue
            m = re.search(r"night runtime staged: (\S+)", line)
            if m:
                try:
                    lc = json.loads((Path(m.group(1)) / "ok.json").read_text()).get("lab_commit", "")[:len(exp_lab) or 7]
                except (OSError, ValueError):
                    lc = "unreadable"
                labs[lc] = labs.get(lc, 0) + 1
            m = re.search(r'"what": "rehearsal-repeats-started".*?"repeats": (\d+)', line)
            if m:
                repeats[m.group(1)] = repeats.get(m.group(1), 0) + 1
    out = []
    fx = (night.get("frames_extra") or {}).get("set")
    if sets:
        out.append({"where": "nights", "key": "night.frames_extra set", "want": fx, "have": sets,
                    "ok": set(sets) == {fx}})
    if labs:
        out.append({"where": "nights", "key": "night runtime lab", "want": exp_lab, "have": labs, "ok": set(labs) == {exp_lab}})
    if repeats and night.get("rerun_discordant") is not None:
        out.append({"where": "nights", "key": "night.rerun_discordant (rehearsal repeats)", "want": str(night["rerun_discordant"]),
                    "have": repeats, "ok": set(repeats) == {str(night["rerun_discordant"])}})
    return out


# --------------------------------------------------------------------------------------------- box half
BOX_PY = r'''
import json, os, glob, hashlib, subprocess, sys
P = json.loads(sys.argv[1])
H = os.path.expanduser("~")
out = {"ready_lab": None, "lab_rev": None, "running_labs": [], "lanes": 0, "lane_labs": {}, "lane_srcs": {},
       "hooks": {}, "dressing": {}, "lighting": {}, "camera": {}, "kit_restore": {}, "kit_dressing": {},
       "task_sha_bad": [], "vla_record": {}, "dress_batch_missing": 0, "layer_id": None, "errors": []}
def bump(d, k):
    k = json.dumps(k, sort_keys=True) if not isinstance(k, str) else k
    d[k] = d.get(k, 0) + 1
try:
    out["ready_lab"] = json.load(open(H + "/jh/READY.json")).get("lab_commit")
except Exception as e:
    out["errors"].append("READY.json: %r" % e)
try:
    out["lab_rev"] = json.load(open(H + "/jh/lab/%s/REVISION.json" % P["lab"])).get("repo_commit")
except Exception as e:
    out["errors"].append("REVISION.json: %r" % e)
labs = set()
for d in glob.glob("/proc/[0-9]*/cmdline"):
    try:
        cmd = open(d, "rb").read().split(b"\0")
        if b"learning.eval.episode" not in cmd and not any(c.endswith(b"serve_eval.py") for c in cmd):
            continue
        cwd = os.readlink(d.replace("cmdline", "cwd"))
        if "/jh/lab/" in cwd:
            labs.add(cwd.split("/jh/lab/")[1].split("/")[0])
    except Exception:
        pass
out["running_labs"] = sorted(labs)
orph = []
for d in glob.glob("/proc/[0-9]*/cmdline"):   # a lane's Isaac server whose lane already exited: it holds a GPU and a port
    try:
        cmd = [c.decode(errors="replace") for c in open(d, "rb").read().split(b"\0")]
        if not any(c.endswith("serve_eval.py") for c in cmd) or "--stage" not in cmd or cmd[0] == "timeout":
            continue
        lane = cmd[cmd.index("--stage") + 1].split("/_gen/")[1].split("/")[0]
        hits = glob.glob(H + "/jh/runs/*/" + lane + "/EXIT")
        if hits:
            orph.append(lane + ":" + d.split("/")[2])
    except Exception:
        pass
out["orphan_servers"] = sorted(orph)
for plan in glob.glob(H + "/jh/runs/*/*/plan.json"):
    try:
        if os.path.getmtime(plan) < P["since"]:
            continue
        eps = json.load(open(plan)).get("episodes") or []
        if not eps or not any(P["marker"] in json.dumps(e.get("jh") or {}) for e in eps):
            continue
        out["lanes"] += 1
        sh = open(os.path.join(os.path.dirname(plan), "lane.sh")).read()
        for tok in sh.split():
            if "/jh/lab/" in tok and tok.startswith(("$HOME/jh/lab/", H + "/jh/lab/", "~/jh/lab/")):
                bump(out["lane_labs"], tok.split("/jh/lab/")[1].split("/")[0].split(":")[0].rstrip(";"))
                break
        m = [x for x in sh.split(":") if "/jh/srcs/" in x]
        bump(out["lane_srcs"], m[0].split("/jh/srcs/")[1].split("/")[0].split()[0] if m else None)
        dressed = False
        for e in eps:
            if P["marker"] not in json.dumps(e.get("jh") or {}):
                continue
            for h in e.get("hooks") or []:
                bump(out["hooks"], h)
            if e.get("task") == "P4a":
                bump(out["dressing"], e.get("lab_dressing"))
                bump(out["lighting"], e.get("lab_lighting"))
                dressed = dressed or bool(e.get("lab_dressing"))
            bump(out["camera"], ((e.get("floor") or {}).get("camera") or {}).get("model"))
            kit = (e.get("params") or {}).get("kit")
            if kit:
                bump(out["kit_restore"], bool(kit.get("restore_branch")))
                bump(out["kit_dressing"], kit.get("dressing"))
                want = P["task_shas"].get(kit.get("tid"))
                if want and kit.get("task_json_sha256") != want:
                    out["task_sha_bad"].append(kit.get("tid"))
            if (e.get("jh") or {}).get("split") == "train" or e.get("split") == "train":
                r = e.get("vla_record") or (e.get("floor") or {}).get("vla_record")   # stage/vlaspec.py: floor.vla_record
                bump(out["vla_record"], {"hz": r.get("hz"), "px": r.get("px")} if r else None)
        if dressed and "veil.dressing.batch" not in sh and "veil.lighting.batch" not in sh:
            out["dress_batch_missing"] += 1
    except Exception as e:
        out["errors"].append("%s: %r" % (plan[-60:], e))
if P.get("dressing") and P.get("src"):
    try:
        r = subprocess.run(["timeout", "60", "python3", "-c",
                            "import sys; sys.path.insert(0, sys.argv[1]); from veil import dressing as VD; "
                            "print(VD.layer_id(sys.argv[2].rsplit('-', 1)[0]))",
                            H + "/jh/srcs/" + P["src"], P["dressing"]], capture_output=True, text=True, timeout=90)
        out["layer_id"] = (r.stdout.strip() or ("error: " + r.stderr.strip()[-200:]))
    except Exception as e:
        out["layer_id"] = "error: %r" % e
out["task_sha_bad"] = sorted(set(out["task_sha_bad"]))
print("CONFORMANCE " + json.dumps(out))
'''


def campaign_boxes(run: Path) -> list[dict]:
    camp = "jh-l1"
    try:
        camp = json.loads((run / "capacity.json").read_text()).get("campaign") or camp
    except (OSError, ValueError):
        pass
    try:
        st = json.loads(FLEET_STATUS.read_text())
    except (OSError, ValueError):
        return []
    return [b for b in st.get("boxes") or [] if b.get("campaign") == camp and b.get("state") == "running"
            and b.get("ready") and (b.get("kind") or "isaac") != "mujoco"]


def probe_box(b: dict, params: dict) -> dict:
    from stage import box as B  # noqa: PLC0415
    bx = B.Box(id=b["id"], ip=b.get("ip") or b.get("public_ip") or b.get("private_ip") or "", name=b.get("name") or "",
               region=b.get("region") or "")
    script = "timeout 100 python3 - " + json.dumps(json.dumps(params)) + " <<'PYEOF'\n" + BOX_PY + "\nPYEOF\n"
    try:
        rc, out, err = B.bash(bx, script, BOX_TIMEOUT_S)
    except Exception as e:  # noqa: BLE001
        return {"box": bx.name, "unreachable": f"{e!r}"[:200]}
    line = next((x for x in out.splitlines() if x.startswith("CONFORMANCE ")), None)
    if rc != 0 or line is None:
        return {"box": bx.name, "unreachable": f"rc {rc}: {(err or out)[-200:]}"}
    return {"box": bx.name, **json.loads(line[len("CONFORMANCE "):])}


def box_checks(rep: dict, exp: dict, want_src: str | None) -> list[dict]:
    """Mismatch rows for one box's report."""
    name = rep["box"]
    rows: list[dict] = []

    def row(key, want, have, ok) -> None:
        rows.append({"where": name, "key": key, "want": want, "have": have, "ok": bool(ok)})

    if rep.get("unreachable"):
        rows.append({"where": name, "key": "probe", "want": "reachable", "have": rep["unreachable"], "ok": None})
        return rows
    lab = exp["lab_commit"]
    if rep.get("orphan_servers"):   # not an exam key: a warning (a stopped lane's server holds its GPU and port)
        rows.append({"where": name, "key": "orphan Isaac servers (lane exited)", "want": [],
                     "have": rep["orphan_servers"], "ok": None})
    row("READY.json lab_commit", lab, rep.get("ready_lab"), rep.get("ready_lab") == lab)
    row("lab tree REVISION", lab, (rep.get("lab_rev") or "")[:9], (rep.get("lab_rev") or "").startswith(lab))
    row("running episodes' lab", [lab] if rep.get("running_labs") else [], rep.get("running_labs"),
        set(rep.get("running_labs") or []) <= {lab})
    if not rep.get("lanes"):
        return rows
    row("lineage lanes' lab", {lab: rep["lanes"]}, rep.get("lane_labs"), set(rep.get("lane_labs") or {}) == {lab})
    if want_src:
        row("lineage lanes' bundle", {want_src: rep["lanes"]}, rep.get("lane_srcs"),
            set(rep.get("lane_srcs") or {}) == {want_src})
    row("hooks", exp["hooks_allowed"], rep.get("hooks"), set(rep.get("hooks") or {}) <= set(exp["hooks_allowed"]))
    if rep.get("dressing"):
        want = exp["lab_dressing"] or "null"
        row("P4a lab_dressing", want, rep["dressing"], set(rep["dressing"]) == {want})
        want_l = exp["lab_lighting"] or "null"
        row("P4a lab_lighting", want_l, rep.get("lighting"), set(rep.get("lighting") or {}) == {want_l})
        row("dressed lanes run the dressing batch", 0, rep.get("dress_batch_missing"), not rep.get("dress_batch_missing"))
    if exp["lab_dressing"] and rep.get("layer_id") is not None:
        row("dressing layer id in the box bundle", exp["lab_dressing"], rep["layer_id"], rep["layer_id"] == exp["lab_dressing"])
    cams = set(rep.get("camera") or {})
    row("camera model", exp["camera_model"] or "null|usb-v1", rep.get("camera"),
        cams <= ({exp["camera_model"]} if exp["camera_model"] else {"null", "usb-v1"}))
    if rep.get("kit_restore"):
        row("kit restore_branch", {"true" if exp["kit_restore_branch"] else "false"}, rep["kit_restore"],
            set(rep["kit_restore"]) == {"true" if exp["kit_restore_branch"] else "false"})
        row("kit dressing", exp["kit_dressing"] or "null", rep.get("kit_dressing"),
            set(rep.get("kit_dressing") or {}) == {exp["kit_dressing"] or "null"})
        row("task.json sha (bundle = checkout)", [], rep.get("task_sha_bad"), not rep.get("task_sha_bad"))
    if rep.get("vla_record"):
        want = json.dumps(exp["vla_record"], sort_keys=True) if exp["vla_record"] else "null"
        row("train cells' VLA recording", want, rep["vla_record"], set(rep["vla_record"]) == {want})
    return rows


# --------------------------------------------------------------------------------------------- the check
def baseline_since(run: Path) -> tuple[float, str]:
    p = run / "conformance" / "baseline.json"
    t, why = time.time() - WINDOW_S, f"last {WINDOW_S // 3600} h"
    try:
        b = json.loads(p.read_text())
        bt = parse_iso(b["since"])
        if bt > t:
            t, why = bt, f"since {b['since']} ({b.get('why', '')[:120]})"
    except (OSError, ValueError, KeyError):
        pass
    return t, why


def check(run: Path, tag: str, boxes: bool = True, exam_path: str | None = None) -> dict:
    run = Path(run)
    ep, exam = load_exam(exam_path)
    exp = expected(exam)
    rows = host_checks(ep, exam, run)
    want_src = None
    try:
        from stage import box as B  # noqa: PLC0415
        want_src = B.want_src()
    except Exception as e:  # noqa: BLE001
        rows.append({"where": "host", "key": "bundle (stage.box.want_src)", "want": "a bundle", "have": f"{e!r}"[:200],
                     "ok": False})
    reps: list[dict] = []
    since, why = baseline_since(run)
    rows += run_checks(run, exam, since)
    if boxes:
        n = lineage_of(run)
        params = {"lab": exp["lab_commit"], "since": since, "marker": f"/runs/lineage-{n}/" if n else str(run),
                  "src": want_src, "dressing": exp["lab_dressing"], "task_shas": task_json_shas(exam)}
        bl = campaign_boxes(run)
        with cf.ThreadPoolExecutor(max(1, min(12, len(bl)))) as ex:
            reps = list(ex.map(lambda b: probe_box(b, params), bl))
        for r in reps:
            rows += box_checks(r, exp, want_src)
    bad = [r for r in rows if r["ok"] is False]
    warn = [r for r in rows if r["ok"] is None]
    out = {"ts": iso(), "tag": tag, "run": str(run), "exam": str(ep), "expected": exp, "bundle": want_src,
           "lanes_since": iso(since), "lanes_window": why, "boxes": len(reps),
           "lanes_seen": sum(int(r.get("lanes") or 0) for r in reps), "ok": not bad,
           "mismatches": bad, "warnings": warn, "rows": rows, "box_reports": reps}
    d = run / "conformance"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{tag}.json").write_text(json.dumps(out, indent=1, default=str) + "\n")
    return out


def summary(rep: dict) -> str:
    s = (f"exam conformance {rep['tag']}: {'OK' if rep['ok'] else 'MISMATCH'} ({len(rep['rows'])} checks, "
         f"{rep['boxes']} boxes, {rep['lanes_seen']} lineage lanes {rep['lanes_window']}; "
         f"{len(rep['warnings'])} warnings)")
    for m in rep["mismatches"][:12]:
        s += f"\n  MISMATCH {m['where']}: {m['key']}: exam {json.dumps(m['want'], default=str)[:120]} | " \
             f"effective {json.dumps(m['have'], default=str)[:160]}"
    for w in rep["warnings"][:6]:
        s += f"\n  warning {w['where']}: {w['key']}: {str(w['have'])[:160]}"
    return s


def enabled(run: Path) -> bool:
    """JH_CONFORMANCE=1 / =0 forces it; unset: on for lineage 4+ run dirs (smokes and fakes never)."""
    v = os.environ.get("JH_CONFORMANCE")
    if v is not None:
        return v == "1"
    n = lineage_of(run)
    return n is not None and n >= 4


def gate(run: Path, gen: int | None, log=print, event=None) -> dict | None:
    """Once per generation (lineage 4+): the check, its event, and fail closed on a mismatch. A checker that cannot
    run (its own bug) is logged and evented loudly and does not stop the round; a mismatch always does."""
    if gen is None or not enabled(run):
        return None
    run = Path(run)
    d = run / "conformance"
    d.mkdir(parents=True, exist_ok=True)
    if (run / FAILED).exists():
        raise RuntimeError(f"exam conformance failed earlier ({(run / FAILED).read_text()[:400]}); an operator "
                           f"fixes the apparatus, records it in change-ledger.jsonl and deletes {run / FAILED}")
    with open(d / f"gen-{gen}.lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)              # the generation's other rounds wait for the first one's check
        f = d / f"gen-{gen}.json"
        if f.exists():
            rep = json.loads(f.read_text())
        else:
            try:
                rep = check(run, f"gen-{gen}")
            except Exception as e:  # noqa: BLE001 - the checker's own failure: loud, never a silent pass
                rep = {"ts": iso(), "tag": f"gen-{gen}", "ok": None, "error": f"{e!r}"[:500], "mismatches": []}
                f.write_text(json.dumps(rep, indent=1) + "\n")
                log(f"EXAM CONFORMANCE CHECK ERROR gen {gen}: {e!r} (the round goes on; fix stage/conformance.py)")
                if event:
                    event(run, {"event": "exam-conformance", "gen": gen, "ok": None, "error": f"{e!r}"[:300]})
                return rep
            log(summary(rep))
            if event:
                event(run, {"event": "exam-conformance", "gen": gen, "ok": rep["ok"], "checks": len(rep["rows"]),
                            "boxes": rep["boxes"], "lanes": rep["lanes_seen"],
                            "mismatches": [f"{m['where']}: {m['key']}" for m in rep["mismatches"]][:20]})
            if not rep["ok"]:
                (run / FAILED).write_text(summary(rep) + "\n")
    if rep.get("ok") is None:
        return rep
    if not rep["ok"]:
        raise RuntimeError("exam conformance MISMATCH (" + "; ".join(f"{m['where']}: {m['key']}"
                                                                     for m in rep["mismatches"][:6]) + ")")
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run", required=True)
    ap.add_argument("--tag", default=f"manual-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}")
    ap.add_argument("--exam", default=None)
    ap.add_argument("--no-boxes", action="store_true")
    a = ap.parse_args(argv)
    rep = check(Path(a.run), a.tag, boxes=not a.no_boxes, exam_path=a.exam)
    print(summary(rep))
    return 0 if rep["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
