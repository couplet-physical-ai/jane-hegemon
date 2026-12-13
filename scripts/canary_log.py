"""The realism-canary log (D99 note 9): every canary window of every task that ever had one, Era 1 included, with the
room and its lighting label, so the canary failure rate per lighting label is a number.

    python3 scripts/canary_log.py build [--out-dir /data/jane-hegemon/era2]   writes canary-log.tsv and canary-log.md
    python3 scripts/canary_log.py --check                                     exit 1 on a malformed record (lists them)

Stdlib only. Sources, in order:
  1. tasks/T*/task.json `validation.canary` (the deciding branch `vs_dressed` when present, else the flat record of
     the early canary): its `windows` (task k/n, control k/n, the window's verdict, time, dir) and `pooled` (the
     pooled verdict; a one-window record's verdict is the task's `outcome`);
  2. /data/jane-hegemon/sealed/ft-validate/<TID>/canary/<window>/task/reality-questions.json for every window dir no
     record names: task k/n from the file, control k/n from the window's own control-dressed (else control) dir; its
     verdict is not recorded ("?") and it counts as a known run that was not recovered.
Lighting label, batch and status come from tasks/diversity-ledger.json (status: the ledger's, else task.json `pool`).
Hero kind: "box" when the ledger's first object class is a box, carton or case, else "non-box" (D69/D87).

Leak rule: tasks without a public package (held-out, sealed) never appear by id: their windows are aggregated as
counts only (per lighting label from the sealed supplement when readable). The blind answers are read only for the
md's call-out list, from public tasks' failed windows in rooms that are not dim, as short quotes.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from tasks import tid as TIDS  # noqa: E402
from tasks import canary_refusals as CR  # noqa: E402  (stdlib only: the per-call records, D69 / D99 note 13)
FTV = Path(os.environ.get("JH_FT_VALIDATE", "/data/jane-hegemon/sealed/ft-validate"))
SEALED_LEDGER = Path(os.environ.get("JH_DIVERSITY_SEALED", "/data/jane-hegemon/sealed/diversity/heldout.json"))
OUT = Path("/data/jane-hegemon/era2")
TID = TIDS.TID_RE
FAMILIES = {0: "pick-and-place", 1: "insertion-assembly", 2: "pouring-scooping", 3: "articulated",
            4: "soft-deformable", 5: "tool-use", 6: "wiping-cleaning", 7: "in-hand-reorienting",
            8: "precise-lab-handling", 9: "long-multi-step"}
LABELS = ("normal", "dim", "bright", "variable")
BOX = re.compile(r"\b(box|carton|case)\b")
COLS = ("task", "era", "family", "batch", "room", "lighting_label", "lighting", "hero_kind", "window", "at",
        "task_k", "task_n", "control_k", "control_n", "window_verdict", "pooled_verdict", "status", "record")
# D99 note 13: per window and per arm (task, dressed control, undressed control), from the stored per-call records
ARMS = (("task", "task"), ("dressed", "control_dressed"), ("undressed", "control"))
ARM_COLS = ("calls", "refused", "refusal_rate", "lost", "lost_rate", "refused_by_q", "worst_probe")
COLS = COLS + ("attempts_max",) + tuple(f"{a}_{c}" for a, _ in ARMS for c in ARM_COLS) + \
    ("second_pass_calls", "void_10pct")
COLS = COLS + ("look",)
# D99 notes 13-14 (rule void-v1, tasks authored for lineage >= 10): the window's rule, its draw ("fresh" = every task
# probe set drawn anew after a void window, "as-before" = task_probes' usual draw) and the void window it replaces
COLS = COLS + ("canary_rule", "draw", "replaces")
# look experiments (D99 notes 10-11, worker era2-realism): canary windows of DEV-SET tasks on a new look key (and the
# same window's re-ask of the task's recorded old-look frames, for a paired comparison). They are not admission
# records: their rows carry `look` (the key, or "recorded" for the old-look re-ask) and never enter the aggregates above.
LOOK_LEDGER = Path(os.environ.get("JH_LOOK_LEDGER", "/data/jane-hegemon/sealed/ft-validate/_realism/look-windows.jsonl"))
# what the blind answers call out in lit scenes: (name, pattern); counted once per answer sentence
CALLOUTS = [
    ("rendered / CG look", r"render|computer[- ]generated|\bCG\b|CGI|3D model|game engine|video ?game"),
    ("simulation named", r"simulat"),
    ("too clean / pristine", r"too clean|very clean|clean,|unusually clean|pristine|spotless|immaculate|no (dust|wear|scuff)"),
    ("even / flat light", r"even(ly)? (light|lit)|very even|uniform(ly)? (light|lit)|flat(-| )?(shaded|light)|flat lighting"),
    ("no noise / grain / compression", r"no (noise|grain)|noise[- ]free|grainy|compression|too sharp|crisp"),
    ("synthetic / artificial", r"synthetic|artificial|fake|staged|mock[- ]?up"),
    ("plastic / toy-like surfaces", r"plastic(ky)? look|toy|smooth(,| and) (untextured|uniform)|untextured|textureless"),
    ("shadows wrong / missing", r"no shadow|shadowless|shadows? (look|are|seem) (wrong|odd|soft)|missing shadow"),
    ("test / evaluation setup", r"test (setup|set-up|rig|environment)|evaluation|benchmark"),
]


def jload(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


# ------------------------------------------------------------------------------------------------ sources
def ledger_index(repo: Path = REPO) -> tuple[dict, list[str]]:
    d = jload(repo / "tasks" / "diversity-ledger.json", {}) or {}
    return {e["task"]: e for e in d.get("tasks") or [] if e.get("task")}, list(d.get("batch_order") or [])


def sealed_index() -> dict | None:
    d = jload(SEALED_LEDGER)
    return {e["task"]: e for e in (d or {}).get("tasks") or [] if e.get("task")} if d else None


_rq_cache: dict[str, dict | None] = {}


def rq(dirpath: str | Path | None) -> dict | None:
    """reality-questions.json of a task/control dir -> {k, n, probes} (None when unreadable)."""
    if not dirpath:
        return None
    key = str(dirpath)
    if key not in _rq_cache:
        d = jload(Path(dirpath) / "reality-questions.json")
        if not isinstance(d, dict) or not isinstance(d.get("probes"), list):
            _rq_cache[key] = None
        else:
            ps = d["probes"]
            _rq_cache[key] = {"k": sum(1 for p in ps if p.get("questions_reality")), "n": len(ps), "probes": ps}
    return _rq_cache[key]


def _verdict(w: dict) -> str:
    v = w.get("window")
    if v in ("pass", "fail"):
        return v
    for k in ("verdict_v2", "verdict", "verdict_v1"):
        if isinstance(w.get(k), bool):
            return "pass" if w[k] else "fail"
    if isinstance(v, str) and v.split(" ")[0] in ("inconclusive", "pending", "void"):
        return v.split(" ")[0]   # a recorded non-verdict (instrument degraded, second window not run, D99 note 13 void)
    return "?"


def _wid(d: str | None) -> str:
    if not d:
        return "?"
    p = Path(d)
    return p.parent.name if p.name in ("task",) else p.name


def record_windows(canary: dict) -> tuple[list[dict], str, list[str]]:
    """task.json validation.canary -> (windows, pooled verdict, problems)."""
    probs = []
    if not isinstance(canary, dict):
        return [], "?", ["canary is not an object"]
    b = canary.get("vs_dressed") if isinstance(canary.get("vs_dressed"), dict) else canary
    wins = b.get("windows") if isinstance(b.get("windows"), list) and b.get("windows") else None
    if wins is None:
        if "reality_questions" not in b:
            return [], "?", ["no windows and no reality_questions"]
        wins = [b]
    out = []
    for w in wins:
        if not isinstance(w, dict):
            probs.append("a window is not an object")
            continue
        k, n = w.get("reality_questions"), w.get("probes")
        ck = w.get("control_reality_questions")
        crun = w.get("control_run") or (b.get("control_run") if len(wins) == 1 else None)
        c = rq(crun)
        if not isinstance(k, int) or not isinstance(n, int):
            probs.append(f"window {_wid(w.get('dir'))}: task k/n missing")
        if not isinstance(ck, int):
            probs.append(f"window {_wid(w.get('dir'))}: control k missing")
        verdict = _verdict(w)
        if verdict == "?":
            probs.append(f"window {_wid(w.get('dir'))}: no verdict")
        out.append({"window": _wid(w.get("dir")), "dir": w.get("dir"), "control_run": crun,
                    "at": w.get("at") or b.get("at") or "",
                    "task_k": k, "task_n": n, "control_k": ck,
                    "control_n": (c or {}).get("n") or n, "window_verdict": verdict, **void_cells(w)})
    pooled = None
    if isinstance(b.get("pooled"), list) and b["pooled"]:
        pooled = _verdict(b["pooled"][-1])
    if pooled in (None, "?"):
        pooled = str(canary.get("outcome") or b.get("outcome") or "")
        pooled = "not-measurable" if pooled.startswith("not measurable") else pooled.split(" ")[0]   # D99 note 13
        if pooled not in ("pass", "fail", "inconclusive", "pending", "not-measurable"):
            pooled = _verdict(b) if len(out) == 1 else "?"
    if pooled == "?":
        probs.append("no pooled verdict / outcome")
    return out, pooled, probs


def void_cells(w: dict) -> dict:
    """D99 notes 13-14: a void-v1 window's rule, draw and the void window it replaces (empty for older rules)."""
    if not w.get("canary_rule") and not w.get("draw"):
        return {}
    d = w.get("draw") or {}
    return {"canary_rule": w.get("canary_rule"), "void_arms": ",".join(w.get("void_arms") or []) or None,
            "draw": ("fresh" if d.get("fresh") else "as-before") if d else None,
            "replaces": _wid(d["replaces"]) if d.get("replaces") else None}


# A window dir holding SUPERSEDED (one line: why) shows a layout of the task that was re-made after it (Hegemon, Nov 24,
# a held-out task): its row is kept for the record with the verdict "superseded" and is never counted (no window or task rate, no
# coverage, no pooling with a window of the current layout).
SUPERSEDED = "superseded.txt"


def superseded_note(w: Path) -> str | None:
    try:
        return (w / SUPERSEDED).read_text().strip().replace("\n", " ") or "superseded layout"
    except OSError:
        return None


def disk_windows(tid_dir: Path) -> list[dict]:
    """Window dirs under <TID>/canary/ with a task/reality-questions.json."""
    out = []
    for w in sorted((tid_dir / "canary").glob("*")):
        t = rq(w / "task")
        if not t:
            continue
        sup = superseded_note(w)
        c = rq(w / "control-dressed") or rq(w / "control")
        at = ""
        wt = w / "window.txt"
        if wt.exists():
            try:
                at = wt.read_text().split()[0]
            except (OSError, IndexError):
                pass
        share = w / "control-shared-from.txt"
        try:
            cbase = Path(share.read_text().strip()) if share.is_file() else w
        except OSError:
            cbase = w
        crun = cbase / "control-dressed" if (cbase / "control-dressed").is_dir() else cbase / "control"
        dr = jload(w / "draw.json")
        out.append({"window": w.name, "dir": str(w / "task"), "control_run": str(crun), "at": at,
                    "task_k": t["k"], "task_n": t["n"],
                    "control_k": (c or {}).get("k"), "control_n": (c or {}).get("n"),
                    "window_verdict": "superseded" if sup else "?", **({"superseded": sup} if sup else {}),
                    **(void_cells({"draw": dr}) if isinstance(dr, dict) else {})})
    return out


def collect(repo: Path = REPO, ftv: Path = FTV) -> dict:
    led, order = ledger_index(repo)
    rows, problems, sealed_wins = [], [], []
    seen_dirs: set[str] = set()
    public = {}
    for p in sorted(d / "task.json" for d in TIDS.task_dirs(repo / "tasks")):
        tj = jload(p)
        if isinstance(tj, dict):
            public[p.parent.name] = tj
    for tid, tj in public.items():
        e = led.get(tid, {})
        fam = tj.get("family")
        era = 2 if (fam is not None or e.get("family")) else 1
        fam_name = FAMILIES.get(fam) if isinstance(fam, int) else (e.get("family") or "pick-and-place")
        objs = e.get("objects") or []
        hero = ("box" if BOX.search(str(objs[0].get("class", ""))) else "non-box") if objs else "?"
        room = re.sub(r"\s+", " ", str(tj.get("room") or re.split(r"[,:]", str(tj.get("setting") or ""), maxsplit=1)[0])).strip().lower() or "?"
        base = {"task": tid, "era": era, "family": fam_name, "batch": e.get("batch") or "?", "room": room,
                "lighting_label": e.get("lighting_label") or "?",
                "lighting": re.sub(r"\s+", " ", str(tj.get("lighting") or ""))[:80].replace("\t", " "),
                "hero_kind": hero, "status": e.get("status") or tj.get("pool") or "?"}
        can = (tj.get("validation") or {}).get("canary")
        recs = []
        if can is not None:
            wins, pooled, probs = record_windows(can)
            problems += [f"{tid}: {x}" for x in probs]
            for w in wins:
                recs.append({**base, **w, "pooled_verdict": pooled, "record": f"tasks/{tid}/task.json"})
                if w.get("dir"):
                    seen_dirs.add(str(Path(w["dir"])))
        for w in disk_windows(ftv / tid):
            if str(Path(w["dir"])) in seen_dirs:
                continue
            recs.append({**base, **w, "pooled_verdict": "superseded" if w.get("superseded") else "?",
                         "record": w["dir"]})
        rows += recs
    # sealed (no public package): counts only
    sidx = sealed_index()
    for d in TIDS.task_dirs(ftv, need=None):
        if d.name in public:
            continue
        for w in disk_windows(d):
            lab = (sidx or {}).get(d.name, {}).get("lighting_label") or "?"
            sealed_wins.append({"lighting_label": lab, "task_key": d.name})
    for r in rows:
        r.update(refusal_cells(r))
    rows.sort(key=lambda r: (r["task"], r["at"], r["window"]))
    for r in rows:
        r["look"] = "recorded"
    look_rows = look_windows(public, led)
    return {"rows": rows, "look_rows": look_rows, "problems": problems, "sealed": sealed_wins, "ledger": led, "batch_order": order,
            "sealed_ledger_readable": sidx is not None}


_arm_cache: dict[str, dict | None] = {}


def look_windows(public: dict, led: dict, path: Path = LOOK_LEDGER) -> list[dict]:
    """The look-experiment ledger (kind window / pooled rows) -> tsv-shaped rows with `look` (public tasks only)."""
    if not path.is_file():
        return []
    wins, pooled = [], {}
    for line in path.read_text().splitlines():
        try:
            x = json.loads(line)
        except ValueError:
            continue
        if x.get("kind") == "window":
            wins.append(x)
        elif x.get("kind") == "pooled":
            for w in x.get("windows") or []:
                pooled[(Path(w).name, x.get("arm_dir"))] = x.get("outcome")
    last = {}
    for x in wins:   # a re-verdict of the same window and arm replaces the earlier row
        last[(Path(x["wdir"]).name, x["arm_dir"])] = x
    out = []
    for (wname, arm_dir), x in sorted(last.items()):
        tid = x.get("tid")
        if tid not in public:
            continue
        tj, e = public[tid], led.get(tid, {})
        objs = e.get("objects") or []
        fam = tj.get("family")
        out.append({"task": tid, "era": 2 if (fam is not None or e.get("family")) else 1,
                    "family": FAMILIES.get(fam) if isinstance(fam, int) else (e.get("family") or "pick-and-place"),
                    "batch": e.get("batch") or "?",
                    "room": re.sub(r"\s+", " ", str(tj.get("room") or re.split(r"[,:]", str(tj.get("setting") or ""),
                                                                                maxsplit=1)[0])).strip().lower() or "?",
                    "lighting_label": e.get("lighting_label") or "?",
                    "lighting": re.sub(r"\s+", " ", str(tj.get("lighting") or ""))[:80].replace("\t", " "),
                    "hero_kind": ("box" if BOX.search(str(objs[0].get("class", ""))) else "non-box") if objs else "?",
                    "window": wname, "at": x.get("at") or "", "task_k": x.get("T"), "task_n": x.get("probes"),
                    "control_k": x.get("C"), "control_n": x.get("probes"), "window_verdict": x.get("window") or "?",
                    "pooled_verdict": pooled.get((wname, arm_dir), "?"), "status": e.get("status") or tj.get("pool") or "?",
                    "record": x.get("wdir", "") + "/" + arm_dir,
                    "look": x.get("look") if x.get("arm") == "new" else "recorded"})
    return out


def arm_dirs(r: dict) -> dict:
    """A window row -> {task, control_dressed, control} dirs (None when not known)."""
    c = Path(r["control_run"]) if r.get("control_run") else None
    dressed = c if c is not None and c.name == "control-dressed" else None
    und = (c.parent / "control") if dressed is not None else c
    return {"task": Path(r["dir"]) if r.get("dir") else None, "control_dressed": dressed, "control": und}


def arm_record(d: Path | None) -> dict | None:
    if d is None:
        return None
    k = str(d)
    if k not in _arm_cache:
        _arm_cache[k] = CR.arm_refusals(d)
    return _arm_cache[k]


def refusal_cells(r: dict) -> dict:
    """D99 note 13 columns for one window row (arms read from their per-call records; '-' when not stored)."""
    out: dict = {"_arms": {}}
    dirs = arm_dirs(r)
    att, second, void = set(), 0, False
    for short, key in ARMS:
        a = arm_record(dirs[key])
        out["_arms"][key] = (str(dirs[key]), a) if a else None
        if not a:
            continue
        if a.get("attempts_max"):
            att.add(str(a["attempts_max"]))
        second += a.get("second_pass_calls") or 0
        void = void or a["lost_rate"] > CR.LOST_MAX
        out.update({f"{short}_calls": a["calls"], f"{short}_refused": a["refused_calls"],
                    f"{short}_refusal_rate": a["refusal_rate"], f"{short}_lost": a["lost"],
                    f"{short}_lost_rate": a["lost_rate"],
                    f"{short}_refused_by_q": "/".join(str(q["refused_calls"]) for q in a["by_question"]),
                    f"{short}_worst_probe": (f"{a['worst_probe']} ({a['by_probe'][a['worst_probe']]['refused_calls']})"
                                             if a.get("worst_probe") else None)})
    if out["_arms"].get("task"):
        out["attempts_max"] = ",".join(sorted(att)) or None
        out["second_pass_calls"] = second
        out["void_10pct"] = "void" if void else "ok"
    return out


# ------------------------------------------------------------------------------------------------ aggregates
def rate(rows: list[dict], key) -> dict:
    """{group: {wf, wn, tf, tn}} over windows with a verdict and tasks with a pooled verdict."""
    out: dict = defaultdict(lambda: {"wf": 0, "wn": 0, "tf": 0, "tn": 0})
    tasks: dict = {}
    for r in rows:
        g = key(r)
        if r["window_verdict"] in ("pass", "fail"):
            out[g]["wn"] += 1
            out[g]["wf"] += r["window_verdict"] == "fail"
        if r["pooled_verdict"] in ("pass", "fail"):
            tasks[(g, r["task"])] = r["pooled_verdict"]
    for (g, _t), v in tasks.items():
        out[g]["tn"] += 1
        out[g]["tf"] += v == "fail"
    return dict(out)


def _pct(f: int, n: int) -> str:
    return f"{f}/{n} ({100 * f / n:.0f}%)" if n else "-"


def failed_nondim_era2(rows: list[dict]) -> list[dict]:
    """Era-2 tasks whose canary failed (pooled, else any window) in a room that is not dim: one row per task."""
    by = defaultdict(list)
    for r in rows:
        if r["era"] == 2 and r["lighting_label"] != "dim":
            by[r["task"]].append(r)
    out = []
    for t, rs in sorted(by.items()):
        pooled = rs[0]["pooled_verdict"]
        wf = [r for r in rs if r["window_verdict"] == "fail"]
        if pooled == "fail" or (pooled != "pass" and wf):
            out.append({"task": t, "rows": rs, "pooled": pooled})
    return out


def callouts(rows: list[dict]) -> list[tuple[str, int, str]]:
    """The most common call-outs in failed windows' blind answers in rooms that are not dim (public tasks only):
    [(name, answers, short quote)]."""
    cnt: Counter = Counter()
    quote: dict[str, str] = {}
    for r in rows:
        if r["window_verdict"] != "fail" or r["lighting_label"] in ("dim", "?") or not r.get("dir"):
            continue
        d = rq(r["dir"])
        for p in (d or {}).get("probes") or []:
            if not p.get("questions_reality"):
                continue
            for a in p.get("answers") or []:
                sents = a.get("flagged_sentences") or []
                hit = set()
                for s in sents:
                    for name, pat in CALLOUTS:
                        m = re.search(pat, s, re.I)
                        if m and name not in hit:
                            hit.add(name)
                            cnt[name] += 1
                            if name not in quote:
                                i, j = max(0, m.start() - 30), min(len(s), m.end() + 30)
                                q = re.sub(r"[*_`]+", "", s[i:j]).strip()
                                quote[name] = re.sub(r"\s+", " ", q)
    return [(n, c, quote.get(n, "")) for n, c in cnt.most_common()]


def refusals_md(rows: list[dict]) -> list[str]:
    """The md's "Refusals" section (D99 note 13): arms with per-call records only; a control run shared by several
    windows counts once in the arm totals."""
    def per_call(a):
        return a and a.get("answers") and a.get("tries_recorded") == a["answers"]

    def agg():
        return {"runs": 0, "calls": 0, "refused": 0, "answers": 0, "lost": 0, "over": 0}

    def add(g, a):
        g["runs"] += 1
        g["calls"] += a["calls"]
        g["refused"] += a["refused_calls"]
        g["answers"] += a["answers"]
        g["lost"] += a["lost"]
        g["over"] += a["lost_rate"] > CR.LOST_MAX

    def cells(g):
        return (f"{g['runs']} | {g['calls']} | {_pct(g['refused'], g['calls'])} | {g['answers']} | "
                f"{_pct(g['lost'], g['answers'])} | {g['over']}")

    names = {"task": "task", "control_dressed": "dressed control", "control": "undressed control"}
    arm, seen = {k: agg() for k in names}, set()
    byq: dict = defaultdict(lambda: {k: agg() for k in names})
    lab, obj = defaultdict(agg), defaultdict(agg)
    void = {"windows": 0, "any": 0, **{k: 0 for k in names}}
    void2 = dict(void)
    for r in rows:
        arms = r.get("_arms") or {}
        if not all(per_call((arms.get(k) or (None, None))[1]) for k in ("task",)):
            continue
        for v, era_ok in ((void, True), (void2, r["era"] == 2)):
            if not era_ok:
                continue
            v["windows"] += 1
            over = [k for k in names if per_call((arms.get(k) or (None, None))[1]) and arms[k][1]["lost_rate"] > CR.LOST_MAX]
            v["any"] += bool(over)
            for k in over:
                v[k] += 1
        t = arms["task"][1]
        add(lab[r["lighting_label"]], t)
        add(obj[r["hero_kind"]], t)
        for k in names:
            x = arms.get(k)
            if not x or not per_call(x[1]) or x[0] in seen:
                continue
            seen.add(x[0])
            add(arm[k], x[1])
            for q in x[1]["by_question"]:
                g = byq[q["q"]][k]
                g["runs"] += 1
                g["calls"] += q["calls"]
                g["refused"] += q["refused_calls"]
                g["answers"] += q["answers"]
                g["lost"] += q["lost"]
                g["over"] += q["lost_rate"] > CR.LOST_MAX
    tot = agg()
    for g in arm.values():
        for k in tot:
            tot[k] += g[k]
    head = "| runs | calls | refused calls | answers | answers lost | runs over 10 % |"
    L = ["", "## Refusals (D69, D99 note 13)", "",
         "From the stored per-call records (`answers[].tries` in each probe's canary.json; the windows whose task arm "
         "has them). A refused call is one the canary model stopped with `stop_reason: refusal` (the cyber safeguard); "
         "an answer is lost when all its calls (at most 7) came back refused, empty or cut. A control run shared by "
         "several windows counts once here. The old empty-answer second pass (a probe re-run once) is not counted in "
         "these totals; its calls are in the tsv's `second_pass_calls`.", "",
         "| arm " + head, "|---|---|---|---|---|---|---|"]
    for k, nm in names.items():
        L.append(f"| {nm} | {cells(arm[k])} |")
    L.append(f"| **all** | {cells(tot)} |")
    L += ["", "### Task arm by room lighting label", "", "| lighting " + head, "|---|---|---|---|---|---|---|"]
    for k in sorted(lab, key=lambda x: (x not in LABELS, LABELS.index(x) if x in LABELS else 0, x)):
        L.append(f"| {k} | {cells(lab[k])} |")
    L += ["", "### Task arm by object class (hero kind)", "", "| hero " + head, "|---|---|---|---|---|---|---|"]
    for k in sorted(obj):
        L.append(f"| {k} | {cells(obj[k])} |")
    L += ["", "### By question (refused calls / calls; answers lost / answers)", "",
          "| question | task | dressed control | undressed control |", "|---|---|---|---|"]
    for q in sorted(byq):
        L.append(f"| Q{q} | " + " | ".join(f"{_pct(byq[q][k]['refused'], byq[q][k]['calls'])}; lost "
                                          f"{_pct(byq[q][k]['lost'], byq[q][k]['answers'])}" for k in names) + " |")
    L += ["", "### Windows that would be void at the 10 % threshold (any arm's lost rate > 10 %)", "",
          "| windows | void (any arm) | task arm over | dressed over | undressed over |", "|---|---|---|---|---|"]
    for nm, v in (("all", void), ("Era 2", void2)):
        L.append(f"| {nm}: {v['windows']} | {_pct(v['any'], v['windows'])} | {v['task']} | {v['control_dressed']} | "
                 f"{v['control']} |")
    return L


# ------------------------------------------------------------------------------------------------ outputs
def tsv(rows: list[dict]) -> str:
    def cell(v):
        return "-" if v is None else str(v).replace("\t", " ").replace("\n", " ")
    return "\t".join(COLS) + "\n" + "".join("\t".join(cell(r.get(c)) for c in COLS) + "\n" for r in rows)


def markdown(c: dict) -> str:
    rows = c["rows"]
    era = {1: [r for r in rows if r["era"] == 1], 2: [r for r in rows if r["era"] == 2]}
    lab = lambda r: r["lighting_label"]  # noqa: E731
    R = {"1": rate(era[1], lab), "2": rate(era[2], lab), "all": rate(rows, lab)}
    labs = [x for x in LABELS] + sorted({r["lighting_label"] for r in rows} - set(LABELS))
    L = ["# Realism-canary log (D99 note 9)", "",
         "Built by `python3 scripts/canary_log.py build` from the task records (Era 1 included); the rows are in "
         "`canary-log.tsv`. A window fails when its blind answers question reality more than the dressed control's "
         "allow (the per-window rule); a task fails on its pooled verdict (two windows at least 30 minutes apart, D86; "
         "a one-window record's verdict is the task's outcome).", "",
         "## Canary failure rate by lighting label", "",
         "| lighting | Era 1 windows | Era 1 tasks | Era 2 windows | Era 2 tasks | all windows | all tasks |",
         "|---|---|---|---|---|---|---|"]
    tot = {k: {"wf": 0, "wn": 0, "tf": 0, "tn": 0} for k in R}
    for lb in labs:
        cells = []
        for k in ("1", "2", "all"):
            s = R[k].get(lb, {"wf": 0, "wn": 0, "tf": 0, "tn": 0})
            for x in s:
                tot[k][x] += s[x]
            cells += [_pct(s["wf"], s["wn"]), _pct(s["tf"], s["tn"])]
        L.append(f"| {lb} | " + " | ".join(cells) + " |")
    L.append("| **all** | " + " | ".join(f"{_pct(tot[k]['wf'], tot[k]['wn'])} | {_pct(tot[k]['tf'], tot[k]['tn'])}"
                                         for k in ("1", "2", "all")) + " |")
    L += ["", "Each cell: failures / runs with a verdict (share). Windows: every canary window; tasks: the task's "
          "pooled verdict (or its single window's).", ""]
    # by family
    F = rate(rows, lambda r: r["family"])
    FL = rate(rows, lambda r: (r["family"], "dim" if r["lighting_label"] == "dim" else "not dim"))
    L += ["### By family", "", "| family | windows | tasks | tasks in dim rooms | tasks in rooms not dim |",
          "|---|---|---|---|---|"]
    for f in sorted(F, key=lambda f: (f != "pick-and-place", f)):
        s, d, nd = F[f], FL.get((f, "dim"), {}), FL.get((f, "not dim"), {})
        L.append(f"| {f} | {_pct(s['wf'], s['wn'])} | {_pct(s['tf'], s['tn'])} | {_pct(d.get('tf', 0), d.get('tn', 0))} | "
                 f"{_pct(nd.get('tf', 0), nd.get('tn', 0))} |")
    H = rate(rows, lambda r: (r["hero_kind"], "Era 2" if r["era"] == 2 else "Era 1"))
    L += ["", "### By hero kind (the ledger's first object class: box / carton / case = box)", "",
          "| hero | era | windows | tasks |", "|---|---|---|---|"]
    for g in sorted(H):
        L.append(f"| {g[0]} | {g[1]} | {_pct(H[g]['wf'], H[g]['wn'])} | {_pct(H[g]['tf'], H[g]['tn'])} |")
    HL = rate(rows, lambda r: (r["hero_kind"], r["lighting_label"]))
    L += ["", "Tasks by hero kind and lighting: " + "; ".join(
        f"{h} {lb} {_pct(HL[(h, lb)]['tf'], HL[(h, lb)]['tn'])}" for h, lb in sorted(HL) if HL[(h, lb)]["tn"]) + "."]
    # the trigger
    nd = failed_nondim_era2(rows)
    L += ["", "## Era-2 canary failures in rooms that are not dim", "",
          f"**{len(nd)}** Era-2 task(s) failed the canary in a room that is not `dim` (trigger: more than two -> a "
          f"lighting realism fix is filed for lineage 10): **{'TRIGGERED' if len(nd) > 2 else 'not triggered'}**.", ""]
    if nd:
        L += ["| task | family | batch | room | lighting | windows (task k/n vs control k/n, verdict) | pooled | status |",
              "|---|---|---|---|---|---|---|---|"]
        for x in nd:
            r0 = x["rows"][0]
            ws = "; ".join(f"{r['window']}: {r['task_k']}/{r['task_n']} vs {r['control_k']}/{r['control_n']} "
                           f"{r['window_verdict']}" for r in x["rows"])
            L.append(f"| {x['task']} | {r0['family']} | {r0['batch']} | {r0['room']} | {r0['lighting_label']} | {ws} | "
                     f"{x['pooled']} | {r0['status']} |")
    co = callouts(rows)
    L += ["", "## What the blind answers call out in lit scenes", "",
          "Failed windows in rooms that are not dim (Era 1 and Era 2, public tasks), the answers' flagged sentences, "
          "counted once per answer per theme:", ""]
    for i, (n, k, q) in enumerate(co[:5], 1):
        L.append(f"{i}. **{n}**: {k} answers (e.g. \"{q}\")")
    if not co:
        L.append("(no flagged sentences stored for those windows)")
    # coverage
    sup = [r for r in rows if r["window_verdict"] == "superseded"]
    rows = [r for r in rows if r["window_verdict"] != "superseded"]
    known = len(rows) + len(c["sealed"])
    rec = sum(1 for r in rows if r["window_verdict"] != "?")
    batches_any = {r["batch"] for r in rows}
    led = c["ledger"]
    none_b = [b for b in c["batch_order"] if b not in batches_any and any(e.get("batch") == b for e in led.values())]
    unrec = Counter(r["batch"] for r in rows if r["window_verdict"] == "?")
    L += ["", "## Coverage", "",
          f"- Known canary windows: **{known}** ({len(rows)} of public tasks: {sum(1 for r in rows if r['record'].endswith('task.json'))} "
          f"from task.json records, {sum(1 for r in rows if not r['record'].endswith('task.json'))} only on disk under "
          f"sealed/ft-validate; {len(c['sealed'])} of tasks without a public package). Recovered with a verdict: "
          f"**{rec} of {known} ({100 * rec / max(1, known):.0f}%)**.",
          f"- Windows on disk without a recorded verdict, by batch: "
          + (", ".join(f"{b} {n}" for b, n in sorted(unrec.items())) or "none") + ".",
          f"- Batches with no canary run at all: {', '.join(none_b) or 'none'}.",
          f"- Tasks with a canary: {len({r['task'] for r in rows})} public "
          f"(Era 1 {len({r['task'] for r in era[1]})}, Era 2 {len({r['task'] for r in era[2]})}).",
          "- Not counted: the canary instrument experiments under the authors' dirs (`_ft7/ab`, `_plook`, ...) and the "
          "shared control runs; they are not task canaries.",
          f"- Windows of a superseded layout (a `{SUPERSEDED}` in the window dir; kept in the tsv with the verdict "
          f"`superseded`, never counted or pooled): "
          + ("; ".join(f"{r['task']} {r['window']} ({r['task_k']}/{r['task_n']} vs {r['control_k']}/{r['control_n']}, "
                       f"at {r['at']})" for r in sup) or "none") + "."]
    L += refusals_md(rows)
    L += void_md(rows)
    sl = Counter(w["lighting_label"] for w in c["sealed"])
    L += ["", "## Tasks without a public package (counts only)", "",
          f"{len(c['sealed'])} canary window(s) of {len({w['task_key'] for w in c['sealed']})} task(s) whose package is "
          f"sealed or held out; verdicts are not recorded outside their sealed dirs. By lighting label"
          f"{'' if c['sealed_ledger_readable'] else ' (sealed supplement not readable: ?)'}: "
          + (", ".join(f"{k} {v}" for k, v in sorted(sl.items())) or "none") + "."]
    L += look_markdown(c.get("look_rows") or [])
    if c["problems"]:
        L += ["", f"## Malformed records ({len(c['problems'])})", ""] + [f"- {p}" for p in c["problems"]]
    return "\n".join(L) + "\n"


def void_md(rows: list[dict]) -> list[str]:
    """The md's void and replacement windows (D99 notes 13-14, rule void-v1; tasks authored for lineage >= 10)."""
    vr = [r for r in rows if r.get("canary_rule") or r.get("draw")]
    L = ["", "## Void and replacement windows (D99 notes 13-14, rule void-v1)", "",
         "Tasks authored for lineage 10 or later. A window in which any arm lost more than 10 % of its answers is "
         "`void`: no verdict, replaced by a later window that draws every task probe set afresh (`fresh`); the 12 "
         "control sets never change. A third void window in a lineage: `not measurable (instrument)`.", ""]
    if not vr:
        return L + ["No void-v1 window recorded yet."]
    L += ["| task | window | at | verdict | arms over 10 % | draw | replaces | pooled |", "|---|---|---|---|---|---|---|---|"]
    for r in vr:
        L.append(f"| {r['task']} | {r['window']} | {r['at']} | {r['window_verdict']} | {r.get('void_arms') or '-'} | "
                 f"{r.get('draw') or '-'} | {r.get('replaces') or '-'} | {r.get('pooled_verdict') or '?'} |")
    nv = sum(r["window_verdict"] == "void" for r in vr)
    nf = sum(r.get("draw") == "fresh" for r in vr)
    return L + ["", f"{nv} void window(s); {nf} window(s) drawn afresh after a void."]


def look_markdown(lr: list[dict]) -> list[str]:
    """The look-experiment section: per task and look, the windows and the pooled verdict; and the pooled failure
    rate per look x hero kind in rooms that are not dim."""
    if not lr:
        return []
    L = ["", "## Look experiments (D99 notes 10-11; dev-set tasks only, not admission records)", "",
         "Canary windows on a new look key, each with the same window's re-ask of the task's own recorded (old-look) "
         "probe frames against the same dressed control (`look` = recorded). Two windows >= 30 min apart pool under "
         "D86's rule. Rows: `canary-log.tsv` with `look` set.", "",
         "| task | hero | lighting | room | look | windows (task k/n vs control k/n, verdict) | pooled |",
         "|---|---|---|---|---|---|---|"]
    by = defaultdict(list)
    for r in lr:
        by[(r["task"], r["look"])].append(r)
    for (t, lk), rs in sorted(by.items()):
        r0 = rs[0]
        ws = "; ".join(f"{r['window']}: {r['task_k']}/{r['task_n']} vs {r['control_k']}/{r['control_n']} "
                       f"{r['window_verdict']}" for r in sorted(rs, key=lambda r: r["at"]))
        pv = next((r["pooled_verdict"] for r in rs if r["pooled_verdict"] != "?"), "?")
        L.append(f"| {t} | {r0['hero_kind']} | {r0['lighting_label']} | {r0['room']} | {lk} | {ws} | {pv} |")
    agg = defaultdict(lambda: [0, 0])
    for (t, lk), rs in by.items():
        pv = next((r["pooled_verdict"] for r in rs if r["pooled_verdict"] in ("pass", "fail")), None)
        if pv is None:
            continue
        lit = "dim" if rs[0]["lighting_label"] == "dim" else "not dim"
        k = (lk, rs[0]["hero_kind"], lit)
        agg[k][1] += 1
        agg[k][0] += pv == "fail"
    if agg:
        L += ["", "Pooled failures by look, hero kind and lighting: " + "; ".join(
            f"{lk} {h} {lit} {_pct(f, n)}" for (lk, h, lit), (f, n) in sorted(agg.items())) + "."]
    return L


MANUAL = re.compile(r"^## .*\bmanual\b", re.I)


def manual_tail(md: Path) -> str:
    """The hand-written sections of the existing log (from the first '## ...manual...' heading to the end), carried over
    by `build` so a rebuild never drops a ruling or a hand note."""
    try:
        lines = md.read_text().splitlines()
    except OSError:
        return ""
    for i, ln in enumerate(lines):
        if MANUAL.match(ln):
            return "\n" + "\n".join(lines[i:]).rstrip("\n") + "\n"
    return ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="scripts/canary_log.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", nargs="?", choices=("build",), default=None)
    ap.add_argument("--check", action="store_true", help="exit 1 when a record is malformed")
    ap.add_argument("--out-dir", default=str(OUT))
    a = ap.parse_args(argv)
    c = collect()
    if a.cmd == "build":
        out = Path(a.out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "canary-log.tsv").write_text(tsv(c["rows"] + (c.get("look_rows") or [])))
        md = out / "canary-log.md"
        md.write_text(markdown(c) + manual_tail(md))
        print(f"wrote {out}/canary-log.tsv ({len(c['rows'])} windows) and canary-log.md")
    if a.check or not a.cmd:
        for p in c["problems"]:
            print(p)
        print(f"{len(c['problems'])} malformed record(s) over {len(c['rows'])} windows")
        return 1 if c["problems"] else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
