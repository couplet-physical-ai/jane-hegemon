#!/usr/bin/env python3
"""D89 rule 1: the night headroom check (measurement only). Read-only on runs/.

    python3 scripts/nightheadroom.py --lineage N --gen K [--out PATH] [--exam FILE]

For every library_in that generation K's candidates start from (the champion's, and each candidate's: its declared
start library, stage/startlib.py, or the lineage's seed library when it declares none) it measures, from the lineage's
own records only ($JH_ROOT/runs/lineage-N/: day arms, rehearsal rows, the rehearse-base caches, round/gen records) and
pack/exams/lineage-N.json:

  G     train cells the last completed day shift on that library_in (Jev on; rounds of gen <= K) completed that
        library_in's cached rehearsal baseline (shared/rehearse-base-<sha8>.json, fast layer alone) did not complete
  R     library_in's twin-done rate (the same cache) on the train cells of the newly graduated tasks: the exam's
        graduated tasks with from_lineage = N-1, the first-time tasks that joined the train pool at this boundary
  D     dead train cells: no twin arm of the lineage (rehearsal first pass and repeats, old and new libraries, the
        rehearse-base caches; each distinct run once) completed them in >= 3 runs. Day shifts (Jev on) are not twin
        runs; the dead cells a day shift did complete are listed beside D
  Δmax  night-diag's oracle (docs/diagnosis/night-stall-l6.md Q2): every cell library_in's rehearsals (either arm)
        ever completed is put at q = 0.97, every other cell keeps library_in's twin p (diag/night_stall_floor.py
        p_of: the cell's rehearsal rows shrunk toward its scenario mean); expected new - old per 84 cells, as the
        range over library_in's full (>= 80 cell) scored rehearsal sets ("pool": the same over every train cell)
  verdict  "no headroom" when G < 8 and R >= 0.80, else "headroom"; "pending" only when a missing number decides it

"done" is the ship rule's sense (night/spool.py _done): success and strict != False; invalid or cutoff rows are not
runs. A number whose record is absent is reported as "pending: <what>", never guessed. Every run row is counted once
(rows are copied between the caches, arms and rehearsal files; exact copies are one run). Rounds and gen dirs with
"void" in their name are skipped. The rehearse-base cache is one lineage-wide file with no generation stamp: it is read
as it stands when the script runs.

Writes only --out (default $JH_ROOT/diag/headroom-lineage-N-gen-K.json; never under runs/) and prints one STATUS line
per library_in. No boxes, lanes, network or LLM calls.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
G_MIN = 8          # D89: G >= 8 is headroom
R_MAX = 0.80       # D89: R < 0.80 is headroom
DEAD_RUNS = 3      # D89: dead = no arm completed the cell in >= 3 runs
Q_REACH = 0.97     # night-diag's oracle q for a reachable cell
FULL_SET = 80      # a "full" rehearsal set (the 84-order cap; night_stall_floor.py)
ROUND_GEN = re.compile(r"^g(\d+)-")


def root() -> Path:
    return Path(os.environ.get("JH_ROOT", "/data/jane-hegemon"))


def jload(p: Path):
    return json.loads(Path(p).read_text())


def done(r: dict):
    """1 done, 0 not done, None not a run (invalid / cutoff), as night/spool.py _done and diag/night_stall_*.py."""
    if not isinstance(r, dict) or "success" not in r or not r.get("valid", True) or r.get("cutoff"):
        return None
    if not r.get("success"):
        return 0
    return 0 if r.get("strict") is False else 1


def cell_of(r: dict) -> str:
    return f"{r['scenario']}|{int(r['seed'])}"


def task_of(cell: str) -> str:
    return cell.split("/", 1)[0]


def rows_of(x) -> list[dict]:
    """Run rows in an arm file (list), a shared cache (dict key -> row) or a rehearsal file (rows.{old,new,reruns})."""
    if isinstance(x, list):
        return [r for r in x if isinstance(r, dict) and "scenario" in r and "seed" in r]
    if isinstance(x, dict):
        if "rows" in x and isinstance(x["rows"], dict):
            rows = x["rows"]
            out = []
            for p in [rows] + list(rows.get("reruns") or []):
                for arm in ("old", "new"):
                    out += rows_of((p or {}).get(arm) or [])
            return out
        return [r for r in x.values() if isinstance(r, dict) and "scenario" in r and "seed" in r]
    return []


def rid(r: dict) -> str:
    return json.dumps(r, sort_keys=True)


def sha8(s: str | None) -> str | None:
    return s[:8] if s else None


class Lineage:
    """The records of runs/lineage-N, read once. Never writes."""

    def __init__(self, run: Path, exam: dict | None, gen: int):
        self.run, self.exam, self.gen = run, exam, gen
        self.notes: list[str] = []
        sl = run / "seed-library.json"
        self.seed_sha = sha8(jload(sl).get("library_sha")) if sl.exists() else None
        self.rounds = [r for r in sorted((run / "rounds").iterdir()) if r.is_dir() and "void" not in r.name
                       and ROUND_GEN.match(r.name) and int(ROUND_GEN.match(r.name).group(1)) <= gen] \
            if (run / "rounds").is_dir() else []

    # ------------------------------------------------------------------ which libraries
    def choice_sha(self, choice: str) -> str | None:
        rec = (((self.exam or {}).get("start_library") or {}).get("choices") or {}).get(choice)
        return sha8(rec.get("library_sha")) if rec else None

    def cand_dir(self, cid: str) -> Path | None:
        m = ROUND_GEN.match(cid)
        if m:
            d = self.run / "gens" / f"gen-{m.group(1)}" / "cands" / cid
            if d.is_dir():
                return d
        return None

    def library_of(self, cid: str) -> tuple[str | None, str, str]:
        """(sha8, name, source) of the library a candidate starts from."""
        rj = self.run / "rounds" / cid / "round.json"
        if rj.exists():
            st = jload(rj)
            s = st.get("start_library")
            if s:
                return sha8(s.get("library_sha")), s.get("choice") or "?", f"rounds/{cid}/round.json"
            if st.get("library_in"):
                return self.seed_sha, "seed", f"rounds/{cid}/round.json (no start library: seed)"
        d = self.cand_dir(cid)
        f = d / "start-library.json" if d else None
        if f is not None and f.is_file():
            try:
                choice = json.loads(f.read_text())["start"]
            except (ValueError, KeyError, TypeError):
                return None, "?", f"{f.relative_to(self.run)} unreadable"
            return self.choice_sha(choice), choice, f"{f.relative_to(self.run)} -> exam start_library"
        if d is not None or cid.startswith("g0-"):
            return self.seed_sha, "seed", "no start-library.json: the lineage's seed library"
        return None, "?", f"no record of candidate {cid}"

    def champion_before(self) -> tuple[str | None, str]:
        k = self.gen
        rec = self.run / "gens" / f"gen-{k}" / "record.json"
        if rec.exists() and jload(rec).get("championBefore"):
            return jload(rec)["championBefore"], f"gens/gen-{k}/record.json championBefore"
        prev = self.run / "gens" / f"gen-{k - 1}" / "record.json"
        if k >= 1 and prev.exists():
            p = jload(prev)
            if p.get("winner"):
                w = p["winner"]
                return (w.get("id") if isinstance(w, dict) else w), f"gens/gen-{k - 1}/record.json winner"
            if p.get("championBefore"):
                return p["championBefore"], f"gens/gen-{k - 1}/record.json championBefore (retained)"
        if k == 0:
            seed = self.run / "rounds" / "g0-jane-harness-seed"
            sid = "g0-jane-harness-seed" if seed.exists() else None
            st = self.run / "state.json"
            if st.exists():
                sid = (jload(st).get("seed") or {}).get("id") or sid
            return sid, "gen 0: the seed"
        st = self.run / "state.json"
        if st.exists():
            s = jload(st)
            if s.get("gen") == k - 1 and (s.get("champion") or {}).get("id"):
                return s["champion"]["id"], "state.json champion"
        return None, "no record of the champion before this generation"

    def starts(self) -> dict:
        """sha8 -> {"name", "from": [who], "sources": [...]} for gen K."""
        out: dict = {}
        pending = []

        def add(sha, name, who, src):
            if sha is None:
                pending.append(f"{who}: {src}")
                return
            e = out.setdefault(sha, {"name": name, "from": [], "sources": []})
            if e["name"] in ("?", "seed") and name not in ("?", "seed"):
                e["name"] = name
            e["from"].append(who)
            e["sources"].append(src)

        champ, why = self.champion_before()
        if champ is None:
            pending.append(f"champion: {why}")
        else:
            sha, name, src = self.library_of(champ)
            add(sha, name, f"champion {champ}", f"{why}; {src}")
        cands = self.run / "gens" / f"gen-{self.gen}" / "cands"
        if self.gen >= 1 and cands.is_dir():
            for d in sorted(cands.iterdir()):
                if d.is_dir() and "void" not in d.name:
                    sha, name, src = self.library_of(d.name)
                    add(sha, name, d.name, src)
        elif self.gen >= 1:
            pending.append(f"gens/gen-{self.gen}/cands absent (generation not drafted)")
        return {"libraries": out, "pending": pending, "champion": champ}

    # ------------------------------------------------------------------ records
    def day_arms(self) -> list[dict]:
        """Completed day shifts (rounds/<id>/arms/day.json; .n1 rounds carry a copy of their round's day)."""
        out = []
        for r in self.rounds:
            p = r / "arms" / "day.json"
            if "." in r.name or not p.exists():
                continue
            sha, name, _ = self.library_of(r.name)
            rows = rows_of(jload(p))
            out.append({"round": r.name, "library": sha, "mtime": p.stat().st_mtime, "rows": rows})
        return out

    def base_cache(self, sha: str) -> dict | None:
        p = self.run / "shared" / f"rehearse-base-{sha}.json"
        if not p.exists():
            return None
        cache = {}
        for r in rows_of(jload(p)):
            d = done(r)
            if d is not None:
                cache[cell_of(r)] = d
        return cache

    def nights(self):
        """(round, night dir, night.json) of every finished night in rounds of gen <= K."""
        for r in self.rounds:
            nd = r / "night"
            if (nd / "night.json").exists():
                yield r.name, nd, jload(nd / "night.json")

    def twin_history(self) -> dict:
        """cell -> [done ...] over every distinct twin run (phase "rehearse": first pass, repeats, both libraries, the
        rehearse-base caches) of the lineage (gen <= K rounds + the shared caches). Day shifts (Jev on) are not twin
        runs: a cell only the floor completes is G's business, not a reachable twin cell (night-diag's B count)."""
        seen: set = set()
        hist = defaultdict(list)

        def take(rows):
            for r in rows:
                d = done(r)
                if d is None or r.get("phase") != "rehearse":
                    continue
                k = rid(r)
                if k in seen:
                    continue
                seen.add(k)
                hist[cell_of(r)].append(d)

        for r in self.rounds:
            for f in sorted((r / "arms").glob("*.json")) if (r / "arms").is_dir() else []:
                take(rows_of(jload(f)))
            for f in sorted((r / "night" / "rehearsals").glob("rehearsal-*.json")) \
                    if (r / "night" / "rehearsals").is_dir() else []:
                take(rows_of(jload(f)))
        sh = self.run / "shared"
        for f in sorted(sh.glob("rehearse-base-*.json")) if sh.is_dir() else []:
            if "void" not in f.name:
                take(rows_of(jload(f)))
        return hist

    def twin_runs(self, sha: str) -> tuple[dict, dict, list]:
        """night-diag's Q2 model (diag/night_stall_floor.py collect), kept exactly so Δmax stays comparable: the rows
        of every rehearsal file of library_in's nights (old and new arms, first pass and repeats; the cached first
        pass counts once per rehearsal that used it) as cell -> [done], scenario -> [done]; and its full scored sets."""
        cell, scen, sets = defaultdict(list), defaultdict(list), []

        def take(rows):
            for r in rows:
                d = done(r)
                if d is None:
                    continue
                cell[cell_of(r)].append(d)
                scen[r["scenario"]].append(d)

        for name, nd, nj in self.nights():
            if sha8(nj.get("library_sha_in")) != sha:
                continue
            for f in sorted((nd / "rehearsals").glob("rehearsal-*.json")):
                x = jload(f)
                take(rows_of(x))
                cs = [f"{c['scenario']}|{int(c['seed'])}" for c in x.get("cells") or []]
                if len(cs) >= FULL_SET and (x.get("score") or {}).get("orders"):
                    sets.append((f"{name}/{f.stem}", list(dict.fromkeys(cs))))
        return cell, scen, sets

    def scored_first_pass(self, sha: str) -> dict:
        """cell -> done of the old first pass recorded in library_in's scored rehearsal files (a cross-check of the
        cache: the cache can hold cells of rehearsals that never wrote a file, or lose cells to a void)."""
        out = {}
        for _, nd, nj in self.nights():
            if sha8(nj.get("library_sha_in")) != sha:
                continue
            for f in sorted((nd / "rehearsals").glob("rehearsal-*.json")):
                for r in ((jload(f).get("rows") or {}).get("old") or []):
                    d = done(r)
                    if d is not None:
                        out[cell_of(r)] = d
        return out


def p_of(cell: dict, scen: dict, k: str, a: float = 1.0) -> float | None:
    """diag/night_stall_floor.py p_of: the cell's twin runs shrunk toward its scenario mean; None with no record."""
    v, sv = cell.get(k, []), scen.get(k.split("|")[0], [])
    if not v and not sv:
        return None
    m = (sum(sv) + 0.5) / (len(sv) + 1)
    return (sum(v) + a * m) / (len(v) + a)


def dmax(cells: list[str], cell: dict, scen: dict, reach: set) -> tuple[float, int] | None:
    ps = [(k, p_of(cell, scen, k)) for k in cells]
    ps = [(k, p) for k, p in ps if p is not None]
    if not ps:
        return None
    gain = sum(max(0.0, Q_REACH - p) for k, p in ps if k in reach)
    return gain * 84.0 / len(ps), len(ps)


def measure(lin: int, gen: int, exam: dict | None, exam_path: str) -> dict:
    run = root() / "runs" / f"lineage-{lin}"
    if not run.is_dir():
        raise SystemExit(f"nightheadroom: {run} does not exist")
    L = Lineage(run, exam, gen)
    st = L.starts()
    days = L.day_arms()
    hist = L.twin_history()
    train = set()
    for d in days:
        train |= {cell_of(r) for r in d["rows"]}
    if exam is None:
        newgrad, ng_pending = [], f"pending: exam {exam_path} absent"
    else:
        tasks = (exam.get("graduated") or {}).get("tasks") or {}
        newgrad = sorted(t for t, v in tasks.items() if v.get("from_lineage") == lin - 1)
        ng_pending = None if newgrad else f"pending: no graduated task with from_lineage {lin - 1} in {exam_path}"
    if train:
        dead = sorted(k for k in train if len(hist.get(k, [])) >= DEAD_RUNS and not any(hist[k]))
        day_done = {cell_of(r) for d in days for r in d["rows"] if done(r) == 1}
        D = {"value": len(dead), "of": len(train), "cells": dead,
             "completed_by_a_day_shift": sorted(k for k in dead if k in day_done),
             "never_done_under_3_runs": sum(1 for k in train if not any(hist.get(k, []))
                                            and len(hist.get(k, [])) < DEAD_RUNS)}
    else:
        D = {"value": "pending: no completed day shift (the train pool) in rounds of gen <= %d" % gen}

    libs = []
    for sha, info in st["libraries"].items():
        e = {"library_in": sha, "name": info["name"], "from": info["from"], "sources": info["sources"]}
        mine = [d for d in days if d["library"] == sha]
        day = max(mine, key=lambda d: (d["mtime"], d["round"])) if mine else None
        cache = L.base_cache(sha)
        scored = L.scored_first_pass(sha)
        # G
        if day is None:
            e["G"] = {"value": f"pending: no completed day shift on {sha} in rounds of gen <= {gen}"}
        elif cache is None:
            e["G"] = {"value": f"pending: no rehearsal baseline cache shared/rehearse-base-{sha}.json (no rehearsal yet)",
                      "day": day["round"]}
        else:
            dd = {}
            for r in day["rows"]:
                v = done(r)
                if v is not None:
                    dd[cell_of(r)] = v
            g = sorted(k for k, v in dd.items() if v == 1 and cache.get(k) == 0)
            gs = sorted(k for k, v in dd.items() if v == 1 and scored.get(k) == 0)
            e["G"] = {"value": len(g), "cells": g, "day": day["round"], "day_done": sum(dd.values()),
                      "day_cells": len(dd), "baseline_cells": len(cache),
                      "day_cells_without_baseline": sum(1 for k in dd if k not in cache),
                      "scored_rehearsals_only": len(gs)}
        # R
        if ng_pending:
            e["R"] = {"value": ng_pending}
        elif cache is None:
            e["R"] = {"value": f"pending: no rehearsal baseline cache shared/rehearse-base-{sha}.json (no rehearsal yet)",
                      "tasks": newgrad}
        else:
            ng = [k for k in cache if task_of(k) in newgrad]
            ngs = [k for k in scored if task_of(k) in newgrad]
            pool = sorted(k for k in train if task_of(k) in newgrad)
            if not ng:
                e["R"] = {"value": f"pending: the baseline cache has no cell of {', '.join(newgrad)}", "tasks": newgrad}
            else:
                e["R"] = {"value": round(sum(cache[k] for k in ng) / len(ng), 4), "done": sum(cache[k] for k in ng),
                          "cells": len(ng), "train_cells": len(pool) if pool else None, "tasks": newgrad,
                          "not_done": sorted(k for k in ng if not cache[k]),
                          "scored_rehearsals_only": (f"{sum(scored[k] for k in ngs)}/{len(ngs)}" if ngs else None)}
        e["D"] = D
        # Δmax
        cell, scen, sets = L.twin_runs(sha)
        if not cell or not train:
            e["dmax"] = {"value": f"pending: no scored rehearsal of {sha}" if not cell else D["value"]}
        else:
            reach = {k for k, v in cell.items() if any(v)}
            pool = dmax(sorted(train), cell, scen, reach)
            per = []
            for name, cs in sets:
                v = dmax(cs, cell, scen, reach)
                if v is not None:
                    per.append({"set": name, "dmax": round(v[0], 2), "cells": v[1]})
            e["dmax"] = {"value": ([min(x["dmax"] for x in per), max(x["dmax"] for x in per)] if per else
                                   f"pending: no full (>= {FULL_SET} cell) scored rehearsal of {sha}"),
                         "pool": round(pool[0], 2) if pool else None, "pool_cells": pool[1] if pool else 0,
                         "q": Q_REACH, "reachable_cells": len(reach), "full_sets": per}
        e["verdict"], e["why"] = verdict(e)
        libs.append(e)
    return {"lineage": lin, "gen": gen, "rule": "D89 rule 1 (measurement only)", "exam": exam_path,
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "champion": st["champion"], "pending": st["pending"], "newly_graduated": newgrad,
            "train_cells": len(train), "thresholds": {"G_min": G_MIN, "R_max": R_MAX, "dead_runs": DEAD_RUNS},
            "libraries": libs,
            "note": "rehearse-base caches are lineage-wide and read as they stand; day, rehearsal and arm records "
                    f"from rounds of gen <= {gen}"}


def num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def verdict(e: dict) -> tuple[str, str]:
    g, r = num(e["G"]["value"]), num(e["R"]["value"])
    if g is not None and g >= G_MIN:
        return "headroom", f"G {g} >= {G_MIN}"
    if r is not None and r < R_MAX:
        return "headroom", f"R {r:.2f} < {R_MAX:.2f}"
    if g is not None and r is not None:
        return "no headroom", f"G {g} < {G_MIN} and R {r:.2f} >= {R_MAX:.2f}"
    miss = [k for k, v in (("G", g), ("R", r)) if v is None]
    return "pending", "missing " + " and ".join(miss)


def status_line(out: dict, e: dict) -> str:
    def fmt(k):
        v = e[k]["value"]
        if k == "R" and num(v) is not None:
            return f"R {v:.2f} ({e['R']['done']}/{e['R']['cells']})"
        if k == "dmax" and isinstance(v, list):
            return f"Δmax +{v[0]:.1f}..+{v[1]:.1f}/84 ({len(e['dmax']['full_sets'])} full sets)"
        if k == "D" and num(v) is not None:
            return f"D {v}/{e['D']['of']}"
        return f"{'Δmax' if k == 'dmax' else k} {v}"
    who = ", ".join(e["from"])
    return (f"STATUS headroom lineage {out['lineage']} gen {out['gen']} library_in {e['library_in']} ({e['name']}; "
            f"{who}): {fmt('G')}, {fmt('R')}, {fmt('D')}, {fmt('dmax')} -> {e['verdict'].upper()} ({e['why']})")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--lineage", type=int, required=True)
    ap.add_argument("--gen", type=int, required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--exam", default=None, help="default: pack/exams/lineage-N.json in this repo")
    a = ap.parse_args(argv)
    exam_path = Path(a.exam) if a.exam else REPO / "pack" / "exams" / f"lineage-{a.lineage}.json"
    exam = jload(exam_path) if exam_path.exists() else None
    out_path = Path(a.out) if a.out else root() / "diag" / f"headroom-lineage-{a.lineage}-gen-{a.gen}.json"
    runs = (root() / "runs").resolve()
    op = out_path.resolve()
    if op == runs or runs in op.parents:
        raise SystemExit(f"nightheadroom: refusing to write under runs/ ({out_path})")
    out = measure(a.lineage, a.gen, exam, str(exam_path))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.name + ".tmp")
    tmp.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    tmp.replace(out_path)
    for p in out["pending"]:
        print(f"STATUS headroom lineage {a.lineage} gen {a.gen}: pending: {p}")
    if not out["libraries"]:
        print(f"STATUS headroom lineage {a.lineage} gen {a.gen}: pending: no library_in resolved")
    for e in out["libraries"]:
        print(status_line(out, e))
    print(f"wrote {out_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
