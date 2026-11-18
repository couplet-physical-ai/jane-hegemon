"""The hand skill's archive audit (D59, docs/concepts/vla-skill.md "The data"): which of the earlier recordings may be
trained on, decided once and frozen into `vla/archive.json` (its sha256 is the exam key's `vla.archive.manifest_sha256`).

    python3 -m vla.archive build [--meta DIR] [--lab DIR] [-o vla/archive.json]   # audit -> the manifest (deterministic)
    python3 -m vla.archive check [--meta DIR] [--lab DIR]                           # rebuild and compare byte for byte
    python3 -m vla.archive summary                                                  # counts of the committed manifest

    arc = load()                      # the committed manifest (parsed)
    idx = index(arc)                  # {episode id: episode record} of the kept episodes (holdback ones included)

Sources (read-only on S3; their meta files are pulled to `--meta` first, layout `<subset path>/meta/*.jsonl`, `SHA256SUMS`,
`manifest.json`, plus the bake-off root `bakeoff_p2a/manifest.json` + `SHA256SUMS`):

- `bakeoff_p2a` (subsets nominal/, chaos_dr/, labday/; LeRobot v2.1, 15 fps; schema BAKEOFF_V1.md in the lab tree);
- `dagger_r1_all` (DAgger: the expert's correction rows only are targets, columns `is_correction`, `actor`).

Per episode, keep or exclude with one reason (the first rule that fails, in this order):

1. the builder's own seed guards, reproduced with the stdlib from the lab tree (`learning/data/seed_guard.py refusal`
   with dev_ok=False, `learning/vla/common/build_p2a.py seed_refusal`): frozen eval ranges, any seed in
   `learning/data/holdout/*.json`, 900000-939999, >= 900000, < 1000, and the source's own seed block;
2. ours: every seed < 900000 (the lineages' forbidden 900000-959999 and the Vault block lie above it), task P1
   (forbidden), the recording split not "train", a chaos-DR scenario that is not `train_ok`, or whose class is a
   chaos v2 physics / compound / restart_* class, or whose class cannot be told from the lab's registry (dropped);
3. success: `is_episode_successful` (DAgger: also `success` and the takeover's `correction_ok`, as its manifest defines
   a successful correction), and the builder's row / FK gates (>= 102 rows, fk_vs_physx_mm < 1.0) re-checked;
4. the instruction: the episode prompt (`meta/tasks.jsonl`) must pass the Veil (`veil.core.lint`) and keep a verb
   (`vla.data.parse_instruction`); a prompt with a hit is dropped, never rewritten.

Kept episodes whose seed is a bake-off `val_p2` seed (seed % 20 == 7; lab day: the chain seed) are `holdback: true`:
kept as held-back TRAIN episodes for our offline eval, never trained on (`vla/data.py select`).

Stdlib only (the round driver and the leak check read it); nothing heavy is imported from the lab tree.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARCHIVE_JSON = HERE / "archive.json"
META_DIR = Path("/data/jane-hegemon/vla/meta/src")
LAB_DIR = Path("/data/jane-hegemon/lab/cb81121")
SCHEMA = "jane-hegemon.vla-archive/v1"
AUDITED = "2026-11-18"          # fixed: the manifest is a deterministic function of its inputs
S3_ROOT = "s3://exowatt-ml-models-340752802981/physical-ai-lab/vla/data/"

# subset -> (path under the meta dir / S3 root, the builder's source tag, its seed block)
SUBSETS = {
    "nominal": ("bakeoff_p2a/nominal", "nominal", (3000, 4399)),
    "chaos_dr": ("bakeoff_p2a/chaos_dr", "chaos_dr", (700000, 799999)),
    "labday": ("bakeoff_p2a/labday", "labday", (600000, 699999)),
    "dagger": ("dagger_r1_all", "dagger", (400000, 499999)),
}
CAM_KEYS = {"top": "observation.images.top", "wrist_l": "observation.images.wrist_l",
            "wrist_r": "observation.images.wrist_r"}
FORBIDDEN_TASKS = ("P1",)
FORBIDDEN_FAMILIES = ("physics", "compound")
FORBIDDEN_PREFIXES = ("restart_",)
MIN_ROWS = 102                   # build_p2a MIN_ROWS
FK_MAX_MM = 1.0                  # build_p2a FK_PHYSX_MAX_MM
SCENE = "lab bench"              # tasks/diversity-ledger.json scene_type: the archive is one lab
LIGHT_SCENARIO = {"light_dim_steps": "dim", "light_flicker": "variable", "exposure_wb": "variable",
                  "glare_lamp": "bright"}

# ------------------------------------------------------------------------------------------------ the lab's seed guards
FROZEN_EVAL = ((900000, 900049, "hold-out sets + chaos v2 validity dev seeds"), (910000, 910191, "chaos v2 suite"),
               (920000, 920309, "lab day (frozen chains)"))   # learning/data/seed_guard.py FROZEN_EVAL
RESERVED = (900000, 939999)
DEV = (0, 999)


def holdout_seeds(lab: Path) -> tuple[frozenset, dict]:
    """Every seed of the lab's `learning/data/holdout/*.json` (seed_guard.holdout_file_seeds) + each file's sha256."""
    seeds, shas = set(), {}
    files = sorted((Path(lab) / "learning/data/holdout").glob("*.json"))
    if not files:
        raise FileNotFoundError(f"{lab}/learning/data/holdout/*.json: none (the lab tree is needed for the audit)")
    for p in files:
        b = p.read_bytes()
        shas[p.name] = hashlib.sha256(b).hexdigest()
        seeds |= {int(e["seed"]) for e in json.loads(b)["episodes"]}
    return frozenset(seeds), shas


def seed_guard_refusal(seed: int, holdout: frozenset) -> str | None:
    """learning/data/seed_guard.py refusal(seed, dev_ok=False), reproduced."""
    seed = int(seed)
    for lo, hi, what in FROZEN_EVAL:
        if lo <= seed <= hi:
            return f"seed {seed} is a frozen eval seed ({what}, {lo}-{hi})"
    if seed in holdout:
        return f"seed {seed} is in learning/data/holdout/*.json"
    if RESERVED[0] <= seed <= RESERVED[1]:
        return f"seed {seed} is in vla-bench's reserved {RESERVED[0]}-{RESERVED[1]}"
    if seed >= 900000:
        return f"seed {seed} >= 900000 (recording seeds are 1000-899999)"
    if seed < 0:
        return f"seed {seed} < 0"
    if DEV[0] <= seed <= DEV[1]:
        return f"seed {seed} is a dev seed (0-999): never published"
    return None


def seed_refusal(seed: int, subset: str, holdout: frozenset) -> str | None:
    """build_p2a.py seed_refusal (the seed guard, then < 1000 / >= 900000, then the source's block), reproduced; the
    DAgger tree gets the same rules with its block 400000-499999."""
    why = seed_guard_refusal(seed, holdout)
    if why:
        return f"reserved / hold-out seed ({why})"
    seed = int(seed)
    if seed < 1000 or seed >= 900000:
        return f"reserved seed {seed}"
    lo, hi = SUBSETS[subset][2]
    if not lo <= seed <= hi:
        return f"seed outside the {subset} block {lo}-{hi}"
    return None


# ------------------------------------------------------------------------------------------------ chaos v2 classes
_POS = re.compile(r'\(\s*"([a-z0-9_]+)"\s*,\s*"(hand|sensing|scene|physics|temporal|compound)"')
_KW = re.compile(r'name\s*=\s*"([a-z0-9_]+)"\s*,\s*family\s*=\s*"(hand|sensing|scene|physics|temporal|compound)"')
_CMP = re.compile(r'_c\(\s*"(cmp_[a-z0-9_]+)"')


def chaos_registry(lab: Path) -> dict:
    """The lab's chaos v2 registry read as text (nothing imported): {"families": {scenario: family or None},
    "train_ok": [...], "unseen": [...], "sha256": {file: sha}}. A scenario named with two families, or with none,
    maps to None (unsure: dropped)."""
    d = Path(lab) / "learning/chaos/v2"
    tok = json.loads((d / "train_ok.json").read_text())
    found: dict[str, set] = defaultdict(set)
    shas = {"train_ok.json": hashlib.sha256((d / "train_ok.json").read_bytes()).hexdigest()}
    for fam in ("hand", "sensing", "scene", "physics", "temporal", "compound"):
        p = d / f"{fam}.py"
        src = p.read_text()
        shas[p.name] = hashlib.sha256(src.encode()).hexdigest()
        for rx in (_POS, _KW):
            for name, f in rx.findall(src):
                found[name].add(f)
        for name in _CMP.findall(src):
            found[name].add("compound")
    names = sorted(set(tok["train_ok"]) | set(tok["unseen"]))
    fams = {n: (next(iter(found[n])) if len(found.get(n, ())) == 1 else None) for n in names}
    return {"families": fams, "train_ok": sorted(tok["train_ok"]), "unseen": sorted(tok["unseen"]), "sha256": shas}


def chaos_problem(scenario: str | None, reg: dict) -> str | None:
    if not scenario:
        return "chaos-DR episode without a scenario"
    fam = reg["families"].get(scenario)
    if scenario not in reg["train_ok"]:
        return f"chaos v2 scenario {scenario} is not train_ok"
    if fam is None:
        return f"chaos v2 scenario {scenario}: class unknown in the lab registry (dropped, unsure)"
    if fam in FORBIDDEN_FAMILIES:
        return f"chaos v2 {fam} class (forbidden)"
    if scenario.startswith(FORBIDDEN_PREFIXES):
        return "chaos v2 restart_* class (forbidden)"
    return None


# ------------------------------------------------------------------------------------------------ helpers
def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def read_sums(p: Path) -> dict:
    out = {}
    for line in Path(p).read_text().splitlines():
        if line.strip():
            sha, _, rel = line.partition("  ")
            out[rel.strip()] = sha.strip()
    return out


def lighting(e: dict, scenario: str | None) -> str:
    """The ledger's lighting label: a lighting scenario's own label, else the drawn high-bay level (dim <= 0.8 <
    normal < 1.2 <= bright)."""
    if scenario in LIGHT_SCENARIO:
        return LIGHT_SCENARIO[scenario]
    hb = ((e.get("randomization") or {}).get("light") or {}).get("highbay_scale")
    if not isinstance(hb, (int, float)):
        return "normal"
    return "dim" if hb <= 0.8 else "bright" if hb >= 1.2 else "normal"


def condition(subset: str, e: dict, scenario: str | None) -> str:
    if subset == "chaos_dr":
        return f"disturbed/{scenario}"
    if subset == "labday":
        return "chained"
    if subset == "dagger":
        return f"correction/{e.get('takeover_reason') or 'other'}"
    return "nominal"


def is_holdback(e: dict) -> bool:
    s = e.get("chain_seed") if e.get("chain_seed") is not None else e.get("seed")
    return e.get("split") in ("val_p2", "val") or int(s) % 20 == 7


# ------------------------------------------------------------------------------------------------ the audit
def audit(meta: Path = META_DIR, lab: Path = LAB_DIR) -> dict:
    from veil import core as VEIL   # noqa: PLC0415  (stdlib)
    from vla.data import parse_instruction   # noqa: PLC0415

    meta, lab = Path(meta), Path(lab)
    holdout, holdout_shas = holdout_seeds(lab)
    reg = chaos_registry(lab)
    root_bytes = (meta / "bakeoff_p2a/manifest.json").read_bytes()
    root = json.loads(root_bytes)
    root_sums = read_sums(meta / "bakeoff_p2a/SHA256SUMS")
    sources: dict = {"bakeoff_p2a": {"s3": root["s3"], "manifest_sha256": sha256_bytes(root_bytes),
                                     "sha256sums_sha256": sha256_bytes((meta / "bakeoff_p2a/SHA256SUMS").read_bytes()),
                                     "builder_commit": root["builder_commit"], "cutoff_utc": root["cutoff_utc"],
                                     "built_utc": root["built_utc"], "filters": root["filters"],
                                     "upstream_excluded": root["excluded"]}}
    kept, excluded, problems = [], [], []
    for subset, (path, tag, block) in SUBSETS.items():
        d = meta / path
        man_bytes = (d / "manifest.json").read_bytes()
        sums_bytes = (d / "SHA256SUMS").read_bytes()
        man = json.loads(man_bytes)
        if subset != "dagger":   # the root manifest pins each subset's manifest and SHA256SUMS
            sub = root["subsets"][subset]
            if sub["manifest_sha256"] != sha256_bytes(man_bytes) or sub["sha256sums_sha256"] != sha256_bytes(sums_bytes):
                raise ValueError(f"{path}: manifest / SHA256SUMS differ from the root manifest's sha256")
            for rel in ("manifest.json", "SHA256SUMS"):
                if root_sums.get(f"{subset}/{rel}") not in (None, sha256_bytes((d / rel).read_bytes())):
                    raise ValueError(f"{path}/{rel}: differs from the root SHA256SUMS")
        else:
            if man.get("sha256sums_sha256") != sha256_bytes(sums_bytes):
                raise ValueError(f"{path}: SHA256SUMS differs from its manifest's sha256")
            snap = json.loads((d / "meta/snapshot.json").read_text())
            sources["dagger_r1_all"] = {"s3": man["s3"], "manifest_sha256": sha256_bytes(man_bytes),
                                        "sha256sums_sha256": sha256_bytes(sums_bytes),
                                        "builder_commit": man["builder_commit"], "cutoff_utc": snap.get("cutoff"),
                                        "published_utc": man.get("published_utc"),
                                        "upstream_skipped": dict(Counter(s["why"] for s in man["summary"]["skipped"]))}
        sums = read_sums(d / "SHA256SUMS")
        info = json.loads((d / "meta/info.json").read_text())
        prompts = {}
        for line in (d / "meta/tasks.jsonl").read_text().splitlines():
            if line.strip():
                t = json.loads(line)
                for tid in t["task_ids"]:
                    prompts[tid] = t["task"]
        chunk = int(info.get("chunks_size") or 1000)
        sources.setdefault("bakeoff_p2a", {}).setdefault("subsets", {})
        rec_src = {"path": path + "/", "manifest_sha256": sha256_bytes(man_bytes),
                   "sha256sums_sha256": sha256_bytes(sums_bytes), "episodes": 0}
        n = 0
        for line in (d / "meta/episodes.jsonl").read_text().splitlines():
            if not line.strip():
                continue
            e = json.loads(line)
            n += 1
            idx = int(e["episode_index"])
            eid = f"{subset}/{idx:06d}"
            task, seed = str(e["task_id"]), int(e["seed"])
            scen = ((e.get("chaos_dr") or {}).get("scenario")) if subset == "chaos_dr" else None
            base = {"id": eid, "subset": subset, "task": task, "seed": seed}
            if e.get("chain_seed") is not None:
                base["chain_seed"] = int(e["chain_seed"])
            why = seed_refusal(seed, subset, holdout)
            if why is None and e.get("chain_seed") is not None:
                why = seed_refusal(int(e["chain_seed"]), subset, holdout)
            if why is None and seed >= 900000:
                why = f"seed {seed} >= 900000 (ours)"
            if why is None and task in FORBIDDEN_TASKS:
                why = f"task {task} (forbidden)"
            if why is None and (e.get("split") not in ("train", "val_p2", "val")
                                or (e.get("randomization") or {}).get("split", "train") != "train"):
                why = f"recording split {e.get('split')!r} / {(e.get('randomization') or {}).get('split')!r}"
            if why is None and subset == "chaos_dr":
                why = chaos_problem(scen, reg)
                if why is None and e.get("perturbed") is not True:
                    why = "chaos-DR episode not perturbed"
            if why is None and e.get("chaos") not in (None, {}) :
                why = "a chaos (v1) perturbation outside the chaos-DR subset"
            if why is None and subset != "chaos_dr" and e.get("chaos_dr"):
                why = "a chaos-DR draw outside the chaos-DR subset"
            if why is None:
                if e.get("is_episode_successful") is not True:
                    why = "not is_episode_successful"
                elif subset == "dagger" and not (e.get("success") is True and (e.get("takeover") or {}).get(
                        "correction_ok") is True and int(e.get("correction_rows") or 0) > 0):
                    why = "not a successful correction"
            if why is None and int(e.get("length") or 0) < MIN_ROWS:
                why = f"fewer than {MIN_ROWS} rows"
            if why is None and not (isinstance(e.get("fk_vs_physx_mm"), (int, float)) and e["fk_vs_physx_mm"] < FK_MAX_MM):
                why = f"fk_vs_physx_mm not < {FK_MAX_MM}"
            text = prompts.get(task)
            tasks_field = e.get("tasks") or []
            if why is None and (not text or tasks_field[:1] != [text]):
                why = "episode prompt differs from meta/tasks.jsonl"
            if why is None and VEIL.lint(text):
                why = "instruction fails the Veil: " + ",".join(sorted({h.word.lower() for h in VEIL.lint(text)}))
            parsed = parse_instruction(text or "")
            if why is None and not parsed["verbs"]:
                why = "instruction keeps no verb"
            files = {"data": info["data_path"].format(episode_chunk=idx // chunk, episode_index=idx)}
            for cam, key in CAM_KEYS.items():
                files[cam] = info["video_path"].format(episode_chunk=idx // chunk, video_key=key, episode_index=idx)
            if why is None:
                missing = [f for f in files.values() if f not in sums]
                if missing:
                    why = f"file(s) missing from SHA256SUMS: {missing[:2]}"
            if why is not None:
                excluded.append({**base, "reason": why})
                continue
            rec = {**base, "source": tag, "source_tag": e.get("source_dataset") or f"{root['id'] if subset != 'dagger' else 'dagger_r1_all'}_{subset}",
                   "rows": int(e["length"]), "frames": int(e["length"]), "instruction": text,
                   "verbs": parsed["verbs"], "objects": parsed["objects"], "scene": SCENE,
                   "lighting": lighting(e, scen), "condition": condition(subset, e, scen),
                   "holdback": is_holdback(e), "split_src": e.get("split"),
                   "files": {k: {"key": path + "/" + v, "sha256": sums[v]} for k, v in files.items()}}
            if subset == "dagger":
                rec["correction_rows"] = int(e.get("correction_rows") or 0)
            if subset == "labday":
                rec.update(chain=e.get("chain"), chain_step=e.get("chain_step"))
            if subset == "chaos_dr":
                rec["chaos_class"] = reg["families"][scen]
            if (e.get("split") == "val_p2") != ((int(e.get("chain_seed") or seed)) % 20 == 7):
                problems.append(f"{eid}: split {e.get('split')} disagrees with the seed % 20 == 7 rule")
            kept.append(rec)
        rec_src["episodes"] = n
        if subset == "dagger":
            sources["dagger_r1_all"]["episodes"] = n
        else:
            sources["bakeoff_p2a"]["subsets"][subset] = rec_src
    totals: dict = defaultdict(lambda: {"kept": 0, "train": 0, "holdback": 0, "rows": 0, "train_rows": 0, "excluded": 0})
    for r in kept:
        t = totals[f"{r['subset']}/{r['task']}"]
        t["kept"] += 1
        t["rows"] += r["rows"]
        if r["holdback"]:
            t["holdback"] += 1
        else:
            t["train"] += 1
            t["train_rows"] += r["rows"]
    for x in excluded:
        totals[f"{x['subset']}/{x['task']}"]["excluded"] += 1
    reasons: dict = defaultdict(Counter)
    for x in excluded:
        reasons[x["subset"]][_reason_class(x["reason"])] += 1
    return {
        "schema": SCHEMA, "audited": AUDITED,
        "doc": "Train-only manifest of the archive recordings for the hand skill (D59, docs/concepts/vla-skill.md). "
               "Built by vla/archive.py from the sources' meta files and the lab tree; frozen; its sha256 is the exam "
               "key's vla.archive.manifest_sha256. holdback episodes are kept for the offline eval, never trained on.",
        "s3_root": S3_ROOT,
        "lab": {"tree": str(lab), "commit": lab.name, "holdout_files": holdout_shas, "chaos_v2": reg["sha256"]},
        "rules": {
            "seed_guard": "learning/data/seed_guard.py refusal(dev_ok=False) + build_p2a.py seed_refusal (reproduced)",
            "seed_blocks": {s: list(v[2]) for s, v in SUBSETS.items()},
            "ours": "seed < 900000; task P1 dropped; recording split train; chaos-DR: train_ok scenario, class not "
                    "physics / compound / restart_*, class known in the registry; is_episode_successful (DAgger: a "
                    "successful correction); >= 102 rows; fk_vs_physx_mm < 1.0; the prompt passes the Veil and keeps a verb",
            "holdback": "bake-off val_p2: seed % 20 == 7 (lab day: chain seed); kept, never trained on",
            "forbidden_tasks": list(FORBIDDEN_TASKS), "forbidden_chaos_families": list(FORBIDDEN_FAMILIES),
            "forbidden_chaos_prefixes": list(FORBIDDEN_PREFIXES),
            "chaos_classes": {k: v for k, v in sorted(reg["families"].items()) if k in reg["train_ok"]},
        },
        "sources": sources,
        "totals": {k: totals[k] for k in sorted(totals)},
        "excluded_by_reason": {s: dict(sorted(c.items())) for s, c in sorted(reasons.items())},
        "counts": {"kept": len(kept), "train": sum(not r["holdback"] for r in kept),
                   "holdback": sum(r["holdback"] for r in kept), "excluded": len(excluded),
                   "rows_train": sum(r["rows"] for r in kept if not r["holdback"])},
        "problems": problems,
        "episodes": kept,
        "excluded": excluded,
    }


def _reason_class(reason: str) -> str:
    for pre in ("reserved / hold-out seed", "seed outside", "task ", "chaos v2 ", "not ", "recording split",
                "instruction fails the Veil", "fewer than", "fk_vs_physx"):
        if reason.startswith(pre):
            return reason if pre in ("task ", "chaos v2 ") else pre.strip()
    return reason


def dumps(arc: dict) -> str:
    """Stable text: top-level keys in order, one episode per line (reviewable diffs)."""
    lines = ["{"]
    keys = list(arc)
    for i, k in enumerate(keys):
        end = "," if i < len(keys) - 1 else ""
        v = arc[k]
        if k in ("episodes", "excluded"):
            lines.append(f"  {json.dumps(k)}: [")
            for j, e in enumerate(v):
                lines.append("    " + json.dumps(e, sort_keys=True, ensure_ascii=False) + ("," if j < len(v) - 1 else ""))
            lines.append("  ]" + end)
        else:
            lines.append(f"  {json.dumps(k)}: " + json.dumps(v, sort_keys=True, ensure_ascii=False) + end)
    lines.append("}")
    return "\n".join(lines) + "\n"


def load(path: Path = ARCHIVE_JSON) -> dict:
    return json.loads(Path(path).read_text())


def file_sha256(path: Path = ARCHIVE_JSON) -> str:
    return sha256_bytes(Path(path).read_bytes())


def index(arc: dict) -> dict:
    """{episode id: record} of the kept episodes (holdback included: callers must honour `holdback`)."""
    return {e["id"]: e for e in arc["episodes"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m vla.archive")
    ap.add_argument("cmd", choices=("build", "check", "summary"))
    ap.add_argument("--meta", default=str(META_DIR))
    ap.add_argument("--lab", default=str(LAB_DIR))
    ap.add_argument("-o", "--out", default=str(ARCHIVE_JSON))
    a = ap.parse_args(argv)
    if a.cmd == "summary":
        arc = load(Path(a.out))
        print(json.dumps({"sha256": file_sha256(Path(a.out)), "counts": arc["counts"],
                          "excluded_by_reason": arc["excluded_by_reason"]}, indent=1))
        return 0
    text = dumps(audit(Path(a.meta), Path(a.lab)))
    if a.cmd == "check":
        same = Path(a.out).read_text() == text
        print(("OK " if same else "DIFFERS ") + a.out)
        return 0 if same else 1
    Path(a.out).write_text(text)
    print(f"{a.out} sha256 {sha256_bytes(text.encode())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
