"""Exam diagnostics after every generation (docs/concepts/exam-repair.md: the duty to look).

    python3 pack/diagnostics.py RUN_DIR [--gen N] [--emit]

Reads the core's records (state.json, evals/*.json, gens/gen-*/record.json) for the current exam digest and reports
findings {kind, severity, scenario?, observed, evidence[]}; --emit appends one `exam-diagnostic` event to
RUN_DIR/events.jsonl and writes RUN_DIR/diagnostics/gen-N.json. Findings never change the exam: a critical one
makes the next stack cycle an exam fix (between lineages, with a revert bundle and a ledger row).

Detectors (Jane versions of the site-EMS exam-integrity set):
  everyone-passes     a scenario with mean L2-off success >= 0.97 over >= 3 arms        (warning; critical if >= 1/3 of dev;
                      info on the exam's declared regression scenarios, dev_reps, D40: saturated by design)
  everyone-fails      a scenario with mean <= 0.03 over >= 3 arms                         (warning; critical if >= 1/3 of dev)
  no-discrimination   a scenario whose cells read identically in every arm               (warning when >= 50 % of dev)
  racy-cells          the champion's re-score disagrees with its promotion run on > 25 % of cells (critical > 35 %)
  pinned-ceiling      the best arm's objective is bit-identical in >= 3 generations and < 1 (critical)
  unreachable-bar     champion + the smallest resolvable gain > the share of cells any arm passed (critical)
  stagnation-plateau  >= 2 generations without a promotion (warning)
  low-validity        an arm with < 95 % valid runs (warning; < 90 % fails the arm in the core)
  llm-errors          an arm (gen, candidate, split, phase) whose shifts asked Jane or Jev and got a real error
                      (shift-scored jane_err / jev_err > 0; injected faults are not errors): critical when a VALID shift
                      carries one (the outcome ran without the model it asked), warning when only invalid, retried
                      attempts did (Nov 17: a wrong gateway path made every Jane call fail open for an hour)
  night-no-llm        a dream-finished whose night made no model call (llm_usd 0)                     (critical)
  night-variance      with >= 2 nights per round (D27): the share of cells whose nights' libraries disagree, per arm
                      (warning >= 0.10: one night alone would have moved that many cells)
  sim-blowups         per round arm, cells hit by a physics blow-up: valid ones (the lab scores a second blow-up as the
                      robot's failure, BAKEOFF A3) and invalid ones (exam `blowup: "invalid"`, lineage 3+: apparatus,
                      dropped from both arms of every paired comparison): warning when an arm has any
  look-skill          D76 (exam key `vlm`): a VLM arm's cells that ran without the look skill (it did not load or went
                      unavailable: stage/lanes.py makes them invalid, apparatus, and retries them): warning when an arm
                      ends with such invalid cells, info when retries recovered them all; critical when a VALID row of a
                      VLM arm says the skill was not there (a silent confound: the candidate scored without its change)
  blowup-decides      a candidate-vs-champion dev comparison (L2 off, paired per night) whose discordant cells include
                      blow-ups: warning; critical when dropping those cells flips the sign of the paired delta
  rehearsal-noise     the night's ship rule against the measured noise floor: the r1-vs-r1 discordance (the two nights'
                      dev L2-off arms of a round whose nights kept the same library), each full rehearsal's W/L with an
                      exact sign-test p, and P(ship | no effect) for the current rule: warning when that exceeds 0.3
  seed-dominated      in one arm, one rep (= one seed's layout across every condition) passes < 30 % while the
                      other reps pass > 60 %: the split measures that layout more than the conditions   (warning)
"""
from __future__ import annotations

import argparse
import os
import re
import json
import time
from collections import defaultdict
from pathlib import Path


FT_TOKEN = re.compile(r"^F[A-Za-z0-9-]+-[0-9a-f]{8}$")
TID = re.compile(r"^(T\d{3,4})/")   # tasks/tid.py TID


def graduated(run: Path) -> set[str]:
    """Graduated (known) task ids of the run's exam (D44); first-time task ids are every other T<nnn>."""
    p = Path(os.environ["JH_EXAM"]) if os.environ.get("JH_EXAM") else \
        Path(__file__).resolve().parents[1] / "pack" / "exams" / f"{run.name}.json"
    try:
        return set(((json.loads(p.read_text()).get("graduated") or {}).get("tasks") or {}))
    except (OSError, ValueError):
        return set()


def cold(rows: list[dict], grad: set[str]) -> list[dict]:
    """Without first-time rows (D44: cold exposure). Diagnostics name scenarios and feed exam repairs, so first-time
    tasks never appear in them: no task, scenario or per-scenario number (the champion's aggregate F is in the dossier
    and the `first-time` events). A row is first-time when its part says so, its id is a first-time held-out token, or
    its scenario is a T<nnn> task that has not graduated."""
    def ft(r: dict) -> bool:
        s = str(r.get("scenarioId") or r.get("real_scenario") or r.get("scenario") or "")
        m = TID.match(s)
        if r.get("part") == "dyn_known":   # L13 (exam dynamics): a known dynamics task, never cold exposure
            return False
        return r.get("part") in ("first_time", "static_first_time") or bool(FT_TOKEN.match(s)) or bool(m and m.group(1) not in grad)
    return [r for r in rows if not ft(r)]


def load_arms(run: Path) -> dict[str, list[dict]]:
    arms = {}
    grad = graduated(run)
    for f in sorted((run / "evals").glob("*.json")):
        if f.stem.startswith("final"):
            continue  # the held-out touch never feeds diagnostics
        try:
            arms[f.stem] = cold(json.loads(f.read_text()), grad)
        except Exception:  # noqa: BLE001
            continue
    return arms


def llm_findings(run: Path, gen: int | None = None) -> list[dict]:
    """From events.jsonl (every arm, day and rehearsal included; works before state.json exists)."""
    arms: dict[tuple, dict] = defaultdict(lambda: {"valid": 0, "invalid": 0, "jane_err": 0, "jev_err": 0, "jane_ok": 0, "n": 0})
    nights = []
    p = run / "events.jsonl"
    if not p.exists():
        return []
    for line in p.read_text().splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if gen is not None and e.get("gen") not in (gen, None):
            continue
        if e.get("event") == "shift-scored":
            a = arms[(e.get("gen"), e.get("candidate"), e.get("split"), e.get("phase"))]
            a["n"] += 1
            je, ve = int(e.get("jane_err") or 0), int(e.get("jev_err") or 0)
            a["jane_ok"] += int(e.get("jane_ok") or 0)
            if je or ve:
                a["valid" if e.get("valid") else "invalid"] += 1
                a["jane_err"] += je
                a["jev_err"] += ve
        elif e.get("event") == "dream-finished" and not float(e.get("llm_usd") if e.get("llm_usd") is not None else 1):
            nights.append(e)
    out = []
    for (g, cand, split, phase), a in sorted(arms.items(), key=lambda kv: str(kv[0])):
        if a["jane_err"] or a["jev_err"]:
            sev = "critical" if a["valid"] and (a["jane_err"] or a["jev_err"] > max(2, 0.05 * a["n"])) else "warning"
            out.append({"kind": "llm-errors", "severity": sev,
                        "arm": f"g{g}:{cand}:{split}:{phase}",
                        "observed": f"jane_err {a['jane_err']}, jev_err {a['jev_err']} over {a['n']} shifts "
                                    f"({a['valid']} valid shift(s) affected, {a['invalid']} invalid/retried); jane_ok {a['jane_ok']}",
                        "evidence": ["events.jsonl shift-scored"]})
    for e in nights:
        out.append({"kind": "night-no-llm", "severity": "critical", "arm": f"g{e.get('gen')}:{e.get('candidate')}:night",
                    "observed": "the night made no model call (llm_usd 0)", "evidence": ["events.jsonl dream-finished"]})
    return out


def look_findings(run: Path, gen: int | None = None) -> list[dict]:
    """D76: the look skill's presence in VLM arms. Counts from the arm-complete events (stage/round.py look_counts: every
    arm, day and rehearsals included); the silent-loss check from the round arms' raw rows (rounds/<cand>/arms/*.json:
    a row with `look` that is valid must have had the skill loaded)."""
    out: list[dict] = []
    p = run / "events.jsonl"
    for line in (p.read_text().splitlines() if p.exists() else []):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("event") != "arm-complete" or not e.get("look_cells"):
            continue
        if gen is not None and e.get("gen") not in (gen, None):
            continue
        inv, lost = int(e.get("look_invalid") or 0), int(e.get("look_lost_attempts") or 0)
        if inv or lost:
            arm = f"g{e.get('gen')}:{e.get('candidate')}:{e.get('split')}:{e.get('phase')}:{e.get('backend')}"
            out.append({"kind": "look-skill", "severity": "warning" if inv else "info", "arm": arm,
                        "observed": f"{lost} attempt(s) of {e['look_cells']} cells ran without the look skill (retried as "
                                    f"apparatus); {inv} cell(s) ended invalid; {e.get('look_loaded')} valid with it",
                        "evidence": ["events.jsonl arm-complete"]})
    rounds = run / "rounds"
    for f in sorted(rounds.glob("*/arms/*.json")) if rounds.exists() else []:
        try:
            rows = json.loads(f.read_text())
        except ValueError:
            continue
        bad = [r for r in rows if isinstance(r, dict) and isinstance(r.get("look"), dict) and r.get("valid")
               and (r["look"].get("problem") or r["look"].get("loaded") is False)]
        if bad:
            out.append({"kind": "look-skill", "severity": "critical", "arm": f"{f.parent.parent.name}:{f.stem}",
                        "observed": f"{len(bad)} valid cell(s) of a VLM arm ran without the look skill "
                                    f"({sorted({r['scenario'] + '#' + str(r.get('seed')) for r in bad})[:4]})",
                        "evidence": [str(f.relative_to(run))]})
    return out


def _blow_any(r: dict) -> bool:
    """A physics blow-up, scored (valid failure) or invalid (exam `blowup: "invalid"`: stage/lanes.py BLOWUP_INVALID)."""
    return "blowup" in str(r.get("failure_mode") or "") or "blow-up" in str(r.get("invalid_reason") or "") \
        or "sim_blowup" in str(r.get("invalid_reason") or "")


def _blow(r: dict) -> bool:
    return bool(r.get("valid")) and _blow_any(r)


def blowup_findings(run: Path, gen: int | None = None) -> list[dict]:
    """Does the physics, rather than Jane, decide anything? From the round arms' raw rows (rounds/<cand>/arms/*.json,
    each night's library separately), so it works for every phase incl. day and rehearsals."""
    out: list[dict] = []
    rounds = run / "rounds"
    if not rounds.exists():
        return out
    cands = None
    champ = None
    if gen is not None:
        rec = run / "gens" / f"gen-{gen}" / "record.json"
        if rec.exists():
            r = json.loads(rec.read_text())
            champ = r.get("championBefore")
            cands = [c["id"] for c in r.get("candidates") or [] if not c.get("screenedOut")]
        elif gen == 0:
            st = run / "state.json"
            champ = json.loads(st.read_text())["champion"]["id"] if st.exists() else None
            cands = [champ] if champ else None
    ids = cands + ([champ] if champ and champ not in cands else []) if cands else [p.name for p in rounds.iterdir() if p.is_dir()]
    for cid in sorted({i.split(".n")[0] for i in ids}):
        for f in sorted((rounds / cid / "arms").glob("*.json")) if (rounds / cid / "arms").exists() else []:
            try:
                rows = cold(json.loads(f.read_text()), graduated(run))
            except ValueError:
                continue
            nb = sum(1 for r in rows if _blow(r))
            ni = sum(1 for r in rows if _blow_any(r) and not r.get("valid"))
            if nb or ni:
                hit = sorted({r['scenario'] + '#' + str(r.get('seed')) for r in rows if _blow_any(r)})[:6]
                obs = f"{nb} of {sum(1 for r in rows if r.get('valid'))} valid cells failed by a physics blow-up"
                if ni:
                    obs = (f"{obs}; {ni} cells invalid by a physics blow-up (apparatus, dropped from paired comparisons)"
                           if nb else f"{ni} cells invalid by a physics blow-up (apparatus, dropped from paired comparisons)")
                out.append({"kind": "sim-blowups", "severity": "warning", "arm": f"{cid}:{f.stem}",
                            "observed": f"{obs} ({hit})", "evidence": [str(f.relative_to(run))]})
    if champ and cands:
        def arm(cid: str, k: int) -> dict:
            p = rounds / cid / "arms" / ("dev-off.json" if k == 0 else f"dev-off-n{k}.json")
            return {(r["scenario"], r["rep"]): r for r in cold(json.loads(p.read_text()), graduated(run))} if p.exists() else {}
        for cid in cands:
            if cid == champ:
                continue
            tot = {"all": [], "excl": []}
            involved, net = 0, 0
            for k in range(8):
                a, b = arm(cid, k), arm(champ, k)
                if not a or not b:
                    break
                for key in a.keys() & b.keys():
                    x, y = a[key], b[key]
                    if not (x.get("valid") and y.get("valid")):
                        continue
                    d = float(bool(x.get("success"))) - float(bool(y.get("success")))
                    tot["all"].append(d)
                    if d and (_blow(x) or _blow(y)):
                        involved += 1
                        net += int(d)
                    elif not (_blow(x) or _blow(y)):
                        tot["excl"].append(d)
            if involved:
                da, de = mean(tot["all"]), mean(tot["excl"]) if tot["excl"] else 0.0
                flip = (da > 0) != (de > 0) or (da < 0) != (de < 0)
                out.append({"kind": "blowup-decides", "severity": "critical" if flip else "warning", "arm": f"{cid} vs {champ}",
                            "observed": f"{involved} discordant dev L2-off cells involve a blow-up (net {net:+d} for the candidate); "
                                        f"paired delta {da:+.3f} with them, {de:+.3f} without",
                            "evidence": [f"rounds/{cid}/arms/dev-off*.json", f"rounds/{champ}/arms/dev-off*.json"]})
    return out


def _night_done(r: dict | None) -> bool:      # night/spool.py _done == "done"
    return bool(r and r.get("valid", True) and r.get("success") and r.get("strict") is not False)


def sign_p(w: int, l: int) -> float:
    import math  # noqa: PLC0415
    n = w + l
    if not n:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(w, l) + 1)) / 2 ** n)


def p_ship_null(n: int, p0: float, margin: int = 0) -> float:
    """P(wins - losses >= margin) when the new library is no different: D ~ Bin(n, p0) discordant cells, each a coin."""
    import math  # noqa: PLC0415
    tot = 0.0
    for d in range(n + 1):
        pd = math.comb(n, d) * p0 ** d * (1 - p0) ** (n - d)
        if pd < 1e-12:
            continue
        tot += pd * sum(math.comb(d, w) for w in range(d + 1) if 2 * w - d >= margin) / 2 ** d
    return tot


def rehearsal_noise_findings(run: Path, gen: int | None = None) -> list[dict]:
    rounds = run / "rounds"
    if not rounds.exists():
        return []
    # the null: a round whose two nights kept the same library (both dev L2-off arms ran it)
    null = []
    for rd in sorted(p for p in rounds.iterdir() if p.is_dir() and ".n" not in p.name):
        a, b = rd / "arms" / "dev-off.json", rd / "arms" / "dev-off-n1.json"
        da, db = rd / "night" / "night.json", rd.with_name(rd.name + ".n1") / "night" / "night.json"
        if not (a.exists() and b.exists()):
            continue
        try:
            same = all(not json.loads(x.read_text()).get("shipped") for x in (da, db)) if da.exists() and db.exists() else False
        except ValueError:
            same = False
        if not same:
            continue
        ra = {(r["scenario"], r["rep"]): r for r in json.loads(a.read_text()) if r.get("valid")}
        rb = {(r["scenario"], r["rep"]): r for r in json.loads(b.read_text()) if r.get("valid")}
        keys = ra.keys() & rb.keys()
        null.append((rd.name, len(keys), sum(_night_done(ra[k]) != _night_done(rb[k]) for k in keys)))
    if not null:
        return []
    n_all, d_all = sum(x[1] for x in null), sum(x[2] for x in null)
    p0 = d_all / n_all
    reh = []
    want = None if gen is None else f"g{gen}-"
    for f in sorted(rounds.glob("*/arms/rehearse-*-new.json")):
        cid = f.parts[-3]
        if want and not cid.startswith(want):
            continue
        old = f.with_name(f.name.replace("-new.json", "-old.json"))
        if not old.exists():
            continue
        new_r = {(r["scenario"], int(r["seed"])): r for r in json.loads(f.read_text()) if r.get("valid")}
        old_r = {(r["scenario"], int(r["seed"])): r for r in json.loads(old.read_text()) if r.get("valid")}
        keys = new_r.keys() & old_r.keys()
        if len(keys) < 60:
            continue
        w = sum(_night_done(new_r[k]) and not _night_done(old_r[k]) for k in keys)
        lo = sum(_night_done(old_r[k]) and not _night_done(new_r[k]) for k in keys)
        reh.append((cid, f.stem.replace("-new", ""), len(keys), w, lo))
    n = 84
    ps = p_ship_null(n, p0)
    lines = [f"{c[:7]} {t}: n {k}, W {w} L {lo}, sign p {sign_p(w, lo):.2f}" for c, t, k, w, lo in reh]
    min_p = min((sign_p(w, lo) for *_, w, lo in reh), default=1.0)
    return [{"kind": "rehearsal-noise", "severity": "warning" if ps > 0.3 else "info", "arm": "night ship rule",
             "observed": f"r1-vs-r1 discordance {d_all}/{n_all} = {p0:.3f} per cell (dev L2-off, two nights with the same "
                         f"library: {', '.join(x[0][:7] for x in null)}); a rehearsal of {n} orders expects "
                         f"{p0 * n:.1f} discordant pairs from noise alone; P(ship | no effect) = {ps:.2f} under "
                         f"wins - losses >= 0 ({p_ship_null(n, p0, 3):.2f} at >= 3); {len(reh)} full rehearsal(s), "
                         f"smallest sign-test p {min_p:.2f}: " + "; ".join(lines),
             "evidence": ["rounds/*/arms/dev-off*.json", "rounds/*/arms/rehearse-*.json"]}]


def mean(xs):
    return sum(xs) / len(xs) if xs else float("nan")


def regression_scenarios(run: Path) -> set[str]:
    """The exam's declared regression (saturated) dev scenarios, D40: JH_EXAM, else pack/exams/<run dir name>.json.
    Empty for an exam without `dev_reps` (lineages 1-2): the detectors are unchanged there."""
    import os  # noqa: PLC0415
    p = Path(os.environ["JH_EXAM"]) if os.environ.get("JH_EXAM") else Path(__file__).resolve().parent / "exams" / f"{run.name}.json"
    try:
        e = json.loads(p.read_text())
    except (OSError, ValueError):
        return set()
    return set((((e.get("dev_reps") or {}).get("regression")) or {}).get("scenarios") or ())


def diagnose(run: Path, gen: int | None = None) -> dict:
    state = json.loads((run / "state.json").read_text())
    arms = load_arms(run)
    dev = {k: v for k, v in arms.items() if k.endswith("-dev") or k.endswith("-champ")}
    findings: list[dict] = []
    by_scen: dict[str, list[float]] = defaultdict(list)
    cells: dict[tuple, dict[str, float]] = defaultdict(dict)
    for tag, rows in dev.items():
        valid = [r for r in rows if r.get("valid")]
        if rows and len(valid) / len(rows) < 0.95:
            findings.append({"kind": "low-validity", "severity": "warning", "arm": tag,
                             "observed": f"{len(valid)}/{len(rows)} valid", "evidence": [f"evals/{tag}.json"]})
        per: dict[str, list[float]] = defaultdict(list)
        for r in valid:
            per[r["scenarioId"]].append(float(r["score"]))
            cells[(r["scenarioId"], r["rep"])][tag] = float(r["score"])
        for s, xs in per.items():
            by_scen[s].append(mean(xs))
    n_scen = max(1, len(by_scen))
    reg = regression_scenarios(run)     # D40: saturated by design (a regression gate): passing is expected there
    for kind, test, word in (("everyone-passes", lambda m: m >= 0.97, "passes"), ("everyone-fails", lambda m: m <= 0.03, "fails")):
        hit = sorted(s for s, ms in by_scen.items() if len(ms) >= 3 and test(mean(ms)))
        expected = {s for s in hit if kind == "everyone-passes" and s in reg}
        counted = len(hit) - len(expected)
        for s in hit:
            findings.append({"kind": kind, "severity": "info" if s in expected else "critical" if counted >= n_scen / 3 else "warning",
                             "scenario": s,
                             "observed": f"mean {mean(by_scen[s]):.2f} over {len(by_scen[s])} arms: every arm {word}"
                                         + ("; a declared regression scenario (exam dev_reps, D40): expected" if s in expected else ""),
                             "evidence": [f"evals/{t}.json" for t in dev]})
    if len(dev) >= 3:
        flat = defaultdict(lambda: [0, 0])
        for (s, _rep), vals in cells.items():
            if len(vals) >= 3:
                flat[s][1] += 1
                flat[s][0] += len(set(vals.values())) == 1
        nd = [s for s, (a, b) in flat.items() if b and a == b]
        if nd and len(nd) >= 0.5 * n_scen:
            findings.append({"kind": "no-discrimination", "severity": "warning", "observed": f"{len(nd)}/{n_scen} scenarios read identically in every arm",
                             "scenarios": sorted(nd)[:50], "evidence": [f"evals/{t}.json" for t in dev]})
    # racy: champion re-score vs its promotion run (same library, same cells)
    for p in state.get("promotions", []):
        a, b = arms.get(f"g{p['gen']}-{p['id']}-dev"), arms.get(f"g{p['gen'] + 1}-champ")
        if a and b:
            ka = {(r["scenarioId"], r["rep"]): r["score"] for r in a if r.get("valid")}
            kb = {(r["scenarioId"], r["rep"]): r["score"] for r in b if r.get("valid")}
            both = set(ka) & set(kb)
            if both:
                flip = sum(ka[c] != kb[c] for c in both) / len(both)
                if flip > 0.25:
                    findings.append({"kind": "racy-cells", "severity": "critical" if flip > 0.35 else "warning", "observed": f"{flip:.0%} of {len(both)} cells flipped on re-score",
                                     "evidence": [f"evals/g{p['gen']}-{p['id']}-dev.json", f"evals/g{p['gen'] + 1}-champ.json"]})
    recs = sorted((run / "gens").glob("gen-*/record.json"), key=lambda q: int(q.parent.name.split("-")[1]))
    bests = []
    for rp in recs:
        rec = json.loads(rp.read_text())
        objs = [c["compare"]["objective"]["cand"] for c in rec.get("candidates", []) if c.get("compare")]
        if objs:
            bests.append(max(objs))
    if len(bests) >= 3 and len(set(bests[-3:])) == 1 and bests[-1] < 1:
        findings.append({"kind": "pinned-ceiling", "severity": "critical", "observed": f"best objective {bests[-1]} in the last 3 generations",
                         "evidence": [str(r.relative_to(run)) for r in recs[-3:]]})
    champ = [r for r in state.get("championRuns", []) if r.get("valid")]
    if champ and cells:
        # ceiling = the share of dev cells some arm has ever passed (a cell nobody passes is not headroom yet)
        ceiling = mean([1.0 if max(v.values()) > 0 else 0.0 for v in cells.values()])
        cm = mean([r["score"] for r in champ])
        need = 1.28 * (0.5 / max(1, len(champ)) ** 0.5)  # ~ one-sided 90 % resolution of a paired difference
        if len(dev) >= 4 and cm + need > ceiling:
            findings.append({"kind": "unreachable-bar", "severity": "critical", "observed": f"champion {cm:.3f} + resolvable gain ~{need:.3f} > ceiling {ceiling:.3f} (cells any arm passed)",
                             "evidence": ["state.json"]})
    findings += llm_findings(run, gen)
    findings += blowup_findings(run, gen)
    findings += look_findings(run, gen)
    findings += rehearsal_noise_findings(run, gen)
    for tag, rows in arms.items():
        ns = [r["metrics"]["night_scores"] for r in rows if r.get("valid") and len((r.get("metrics") or {}).get("night_scores") or []) >= 2]
        if ns:
            dis = sum(1 for x in ns if len(set(x)) > 1)
            findings.append({"kind": "night-variance", "severity": "warning" if dis / len(ns) >= 0.10 else "info", "arm": tag,
                             "observed": f"nights disagree on {dis}/{len(ns)} cells ({dis / len(ns):.2f})",
                             "evidence": [f"evals/{tag}.json"]})
    for tag, rows in arms.items():
        reps: dict = defaultdict(list)
        for r in rows:
            if r.get("valid"):
                reps[r.get("rep")].append(float(r["score"]))
        if len(reps) >= 3:
            rate = {k: mean(v) for k, v in reps.items() if v}
            low = [k for k, x in rate.items() if x < 0.3]
            if low and all(x > 0.6 for k, x in rate.items() if k not in low):
                findings.append({"kind": "seed-dominated", "severity": "warning", "arm": tag,
                                 "observed": "rep " + ", ".join(str(k) for k in low) + " passes "
                                             + ", ".join(f"{rate[k]:.2f}" for k in low) + " vs "
                                             + ", ".join(f"{rate[k]:.2f}" for k in rate if k not in low) + " for the other reps",
                                 "evidence": [f"evals/{tag}.json"]})
    if state.get("streak", 0) >= 2:
        findings.append({"kind": "stagnation-plateau", "severity": "warning", "observed": f"{state['streak']} generations without a promotion", "evidence": ["state.json"]})
    return {"gen": gen if gen is not None else state.get("gen"), "examDigest": state.get("examDigest"), "arms": sorted(dev),
            "findings": findings, "critical": sum(f["severity"] == "critical" for f in findings)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run")
    ap.add_argument("--gen", type=int)
    ap.add_argument("--emit", action="store_true")
    a = ap.parse_args(argv)
    run = Path(a.run)
    out = diagnose(run, a.gen)
    if a.emit:
        d = run / "diagnostics"
        d.mkdir(exist_ok=True)
        (d / f"gen-{out['gen']}.json").write_text(json.dumps(out, indent=1))
        with open(run / "events.jsonl", "a") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": "exam-diagnostic",
                                "gen": out["gen"], "examDigest": out["examDigest"], "findings": out["findings"]}) + "\n")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
