#!/usr/bin/env python3
"""D113 replay, step 1 (branch l10-gate-closed): a COPY of lineage 9's live generation 1 with lineage 10's gate key on.

    JH_EXAM=pack/exams/lineage-9.json python3 lineages/lineage-10/gate-closed-tools/replay_setup.py --dst DIR [--src RUN]

Read-only on --src (default /data/jane-hegemon/runs/lineage-9): only JSON state is copied (no shifts, no libraries):
state.json, evals/*.json, gens/gen-1/ (drafted, dossier, required, cands), seed/, rounds/<id>/round.json and arms/*.json.
- exam: DST/../../exam.json = lineage 9's exam + champion_repeat {gate: true, from_gen: 1, guard: true, lanes: "first"}.
- the champion repeat AS IT STANDS NOW: each of its stage arms (g1-champ-repeat-off/on, nights 0 and 1) is the finished
  arm's cache when there is one, else assembled from the live run's per-cell results (shifts/<arm>/<cell>/spec.json +
  result.json, stage.lanes.build_row, read-only); a cell with no result yet is an invalid row ("not finished at <ts>").
  So stage's own eval reads the partial repeat from its arm cache, without lanes.
- the generation's candidates: their nights are still running in lineage 9, so their dev arms are stand-ins: the
  champion's own generation-0 dev rows (evals/g1-<id>-dev.json, the core's cache; rounds/<id>/arms/dev-*.json, so their
  rounds are done and the bound's clock starts there). Written to the copy only.
Prints one JSON line: {dst, exam, champion, arms: {name: {source, n, valid}}, candidates}.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import time
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="/data/jane-hegemon/runs/lineage-9")
    ap.add_argument("--dst", required=True)
    a = ap.parse_args()
    src, dst = Path(a.src), Path(a.dst)
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    from stage import lanes
    from stage import round as R

    def cp(rel: str) -> None:
        s, d = src / rel, dst / rel
        if s.is_dir():
            shutil.copytree(s, d, ignore=shutil.ignore_patterns("*.log", "shifts", "night", "spec"))
        elif s.is_file():
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, d)

    for rel in ("state.json", "seed", "seed-library.json", "gens/gen-1/drafted.json", "gens/gen-1/dossier.md",
                "gens/gen-1/required.json", "gens/gen-1/cands"):
        cp(rel)
    for p in sorted((src / "evals").glob("*.json")):
        cp(f"evals/{p.name}")
    for rd in sorted((src / "rounds").iterdir()):
        if not rd.is_dir():
            continue
        cp(f"rounds/{rd.name}/round.json")
        for p in sorted((rd / "arms").glob("*.json")) if (rd / "arms").is_dir() else []:
            cp(f"rounds/{rd.name}/arms/{p.name}")
    exam = json.loads(Path(os.environ["JH_EXAM"]).read_text())
    exam["champion_repeat"] = {"gate": True, "from_gen": 1, "guard": True, "lanes": "first"}
    exam_out = dst.parent.parent / "exam.json"
    exam_out.write_text(json.dumps(exam, indent=1) + "\n")

    st = json.loads((dst / "state.json").read_text())
    champ = st["champion"]["id"]
    cr = src / "rounds" / champ
    rj = json.loads((cr / "round.json").read_text())
    nights = len(rj.get("library_outs") or [rj.get("library_out")])
    spec = json.loads((cr / "g1-champ-repeat.scenarios.json").read_text())
    off_cells = R.dev_off_cells(spec["scenarios"], int(spec["reps"]), exam)
    on_cells = R.cells_for("dev", spec["scenarios"], exam.get("dev_on_reps", [0]), exam)
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    arms: dict = {}
    for base, cells in (("g1-champ-repeat-off", off_cells), ("g1-champ-repeat-on", on_cells)):
        for k in range(nights):
            name = base if k == 0 else f"{base}-n{k}"
            cache = cr / "arms" / f"{name}.json"
            if cache.exists():
                rows = json.loads(cache.read_text())
                arms[name] = {"source": "finished arm (cache)", "n": len(rows), "valid": sum(1 for r in rows if r.get("valid"))}
                continue
            got: dict = {}
            sh = cr / "shifts" / name
            for d in sorted(sh.iterdir()) if sh.is_dir() else []:
                try:
                    sp = json.loads((d / "spec.json").read_text())
                    res = json.loads((d / "result.json").read_text()) if (d / "result.json").exists() else None
                except (OSError, ValueError):
                    continue
                jh = sp.get("jh") or {}
                if res is not None:
                    got[(jh.get("scenario"), int(jh.get("rep", -1)))] = lanes.build_row(sp, res, {})
            rows = []
            for c in cells:
                r = got.get((c["scenario"], int(c["rep"])))
                rows.append(r if r is not None else {**c, "valid": False, "success": False, "strict": False,
                                                     "invalid_reason": f"replay: not finished at {now}", "usd": 0.0})
            (dst / "rounds" / champ / "arms").mkdir(parents=True, exist_ok=True)
            (dst / "rounds" / champ / "arms" / f"{name}.json").write_text(json.dumps(rows))
            arms[name] = {"source": f"assembled from the live per-cell results at {now}", "n": len(rows),
                          "valid": sum(1 for r in rows if r.get("valid"))}
    # the candidates' stand-in dev arms (their real ones do not exist yet)
    ids = json.loads((dst / "gens/gen-1/drafted.json").read_text())["ids"]
    g0 = json.loads((dst / "evals" / "g0-dev.json").read_text())
    for cid in ids:
        rows = [{**r, "runId": r["runId"].replace("g0-dev:", f"g1-{cid}-dev:", 1)} for r in g0]
        (dst / "evals" / f"g1-{cid}-dev.json").write_text(json.dumps(rows))
        ad = dst / "rounds" / cid / "arms"
        ad.mkdir(parents=True, exist_ok=True)
        for f in ("dev-off.json", "dev-on.json", "dev-off-n1.json", "dev-on-n1.json"):
            if (dst / "rounds" / champ / "arms" / f).exists():
                shutil.copy(dst / "rounds" / champ / "arms" / f, ad / f)
        rjc = dst / "rounds" / cid / "round.json"
        j = json.loads(rjc.read_text()) if rjc.exists() else {"cand": cid}
        j.update(done=True, library_out=rj.get("library_out"), library_outs=rj.get("library_outs"),
                 replay_note="stand-in: the champion's generation-0 dev rows (its real nights are still running)")
        rjc.write_text(json.dumps(j, indent=1))
    print(json.dumps({"dst": str(dst), "exam": str(exam_out), "champion": champ, "nights": nights, "arms": arms,
                      "candidates": ids, "expected_dev_rows": len(off_cells)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
