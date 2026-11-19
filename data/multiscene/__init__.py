"""The multi-scene train-only data set for lineage 4's learned skills (D68; docs/concepts/multiscene.md).

Every learned model in the stack trained on frames from one P4a bench under one light: Jane's hand checker (the r1 L1
checker, a frozen ResNet-18 + a logistic head), the look skill (D61) and the hand skill (D59). That is the trap D60
measures: a vision model fit on one room learns the room, not the action. This set adds rooms, train-only.

Sources (re-checked at every build and at every use, data/multiscene/leak.py):
- P4a train seeds under the lab dressing the lineage-4 exam pins (veil.lab_dressing), offsets 2..15 of each scenario's
  train block (stage/exam.py SPLITS train; offsets 0..1 are the lineages' own train cells, 16..19 the D41 reserve);
- every authored first-time task whose task.json says "pool": "dropped" at build time, on fresh seeds in the block
  880000-889999 (`kit_seed`), which no validation, dev, guard, parity, held-out, first-time or Vault seed uses.
Never a ready task, a task without a pool (lineage 3's), anything under /data/jane-hegemon/sealed, or a dev / guard /
held-out / first-time cell.

Modules: plan (episode specs), rec (the box hook: frames, state, ground truth, the person's hand), batch (the box's
batch with the hand layer), run (boxes), build (the set: manifest, leak check, diversity), leak (the checks),
handfit (the hand checker's leave-scene-out fit). Stdlib only here.
"""
from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROOT = Path(os.environ.get("JH_MSDATA_ROOT", "/data/jane-hegemon/msdata"))
S3_PREFIX = "s3://exowatt-jane-hegemon-archive/data/multiscene/"
SCHEMA = "jane-hegemon.multiscene/v1"

# the seed block of the dropped first-time tasks' episodes (D68): below the lab's 900000 guard (so the hand skill's
# frozen archive check admits them) and outside every block of the lab's own recordings (vla/archive.py SUBSETS:
# 3000-4399, 400000-499999, 600000-699999, 700000-799999) and of ours (stage/exam.py SPLITS, FORBIDDEN, the Vault)
SEED_LO, SEED_HI = 880000, 889999
TASK_STRIDE = 200          # per task: 10 (condition, profile) slots of 20 seeds
P4A_OFFSETS = tuple(range(2, 16))  # train-block offsets used for P4a (0..1: the lineages' train cells; 16..19: D41)
PROFILES = ("reg", "hard")


def kit_seed(tid: str, condition_index: int, profile: str, offset: int) -> int:
    """The seed of a dropped task's episode: 880000 + 200 x (task number - 400) + 20 x (condition x 2 + profile) +
    offset (offset 0..19, at most 5 conditions). Raises ValueError outside the block."""
    n = int(str(tid)[1:])
    if not (400 <= n <= 449) or not 0 <= int(offset) < 20 or not 0 <= int(condition_index) < 5 or profile not in PROFILES:
        raise ValueError(f"kit_seed({tid!r}, {condition_index}, {profile!r}, {offset}): outside the multi-scene block")
    s = SEED_LO + TASK_STRIDE * (n - 400) + 20 * (2 * int(condition_index) + PROFILES.index(profile)) + int(offset)
    if not SEED_LO <= s <= SEED_HI:
        raise ValueError(f"seed {s} outside {SEED_LO}-{SEED_HI}")
    return s


def p4a_seed(exam: dict, condition: str, profile: str, offset: int) -> int:
    """A P4a train seed: the exam's per-cell train block of (condition, profile), at `offset` (P4A_OFFSETS)."""
    if int(offset) not in P4A_OFFSETS:
        raise ValueError(f"P4a offset {offset}: want one of {P4A_OFFSETS}")
    conds, profs = list(exam["conditions"]), list(exam["profiles"])
    stride = int((exam.get("seed_scheme") or {}).get("stride", 20))
    base = int(exam["seeds"]["train_base"])
    base -= base % stride
    return base + stride * (conds.index(condition) * len(profs) + profs.index(profile)) + int(offset)
