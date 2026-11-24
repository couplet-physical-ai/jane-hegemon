"""D122 addendum item 8 (exam key `gpu_kinds`, lineage 11+; worker era2-l11-gate): scored cells on two GPU kinds by a
fixed map, the same for every arm.

    "gpu_kinds": {
      "kinds": {"4500": {"types": ["g7.8xlarge"], "model": "NVIDIA RTX PRO 4500 Blackwell Server Edition"},
                "6000": {"types": ["g7e.4xlarge"], "model": "NVIDIA RTX PRO 6000 Blackwell Server Edition"}},
      "default": "4500",
      "share": {"6000": 0.10},                 # fraction of scored cells mapped to that kind (fixed at the freeze)
      "salt": "lineage-11",                    # fixed at the freeze
      "rehearsal": {"6000": [3, 8]}            # night indexes whose rehearsals (both legs) run on that kind; others default
    }

Map: u = sha256(salt | scenario | seed | rep | on/off) as a fraction in [0, 1); kinds in sorted name order take
consecutive slices of [0, 1) by their share, the default the rest. A cell's key holds the task (in the scenario id),
the scenario, the seed, the repetition and help on/off: never the arm, the night, the generation, the box or the time,
so a candidate, the champion repeat, the null, the reference arm, the guard and a final put every cell on the same kind.
Without the key every function answers None and nothing routes (today's behaviour)."""
from __future__ import annotations

import hashlib


def spec_of(exam: dict | None) -> dict | None:
    """The exam's validated `gpu_kinds` block, or None (no key). A malformed block raises (fail closed)."""
    g = (exam or {}).get("gpu_kinds")
    if g is None:
        return None
    if not isinstance(g, dict):
        raise ValueError("exam gpu_kinds must be an object")
    kinds = g.get("kinds")
    if not isinstance(kinds, dict) or len(kinds) < 2:
        raise ValueError("exam gpu_kinds.kinds must name at least two kinds")
    for name, k in kinds.items():
        if not isinstance(k, dict) or not k.get("types") or not isinstance(k["types"], list) or not k.get("model"):
            raise ValueError(f"exam gpu_kinds.kinds.{name} needs types (list) and model")
    seen: dict[str, str] = {}
    for name, k in kinds.items():
        for t in k["types"]:
            if t in seen:
                raise ValueError(f"exam gpu_kinds: instance type {t} is in two kinds ({seen[t]}, {name})")
            seen[t] = name
    default = g.get("default")
    if default not in kinds:
        raise ValueError(f"exam gpu_kinds.default {default!r} is not a kind")
    share = g.get("share") or {}
    if not isinstance(share, dict) or any(n not in kinds or n == default for n in share):
        raise ValueError("exam gpu_kinds.share names kinds other than the default")
    if any(not isinstance(v, (int, float)) or v < 0 for v in share.values()) or sum(share.values()) > 1:
        raise ValueError("exam gpu_kinds.share: fractions >= 0 summing to <= 1")
    if not isinstance(g.get("salt"), str) or not g["salt"]:
        raise ValueError("exam gpu_kinds.salt must be a non-empty string (fixed at the freeze)")
    reh = g.get("rehearsal") or {}
    if not isinstance(reh, dict) or any(n not in kinds for n in reh):
        raise ValueError("exam gpu_kinds.rehearsal names unknown kinds")
    idx = [i for v in reh.values() for i in v]
    if any(not isinstance(i, int) or i < 0 for i in idx) or len(idx) != len(set(idx)):
        raise ValueError("exam gpu_kinds.rehearsal: distinct night indexes >= 0, each under one kind")
    return g


def cell_key(scenario: str, seed: int, rep: int, l2_on: bool) -> str:
    return f"{scenario}|{int(seed)}|{int(rep)}|{'on' if l2_on else 'off'}"


def frac(salt: str, key: str) -> float:
    h = hashlib.sha256(f"{salt}|{key}".encode()).digest()
    return int.from_bytes(h[:8], "big") / 2.0 ** 64


def kind_of_cell(exam: dict | None, scenario: str, seed: int, rep: int, l2_on: bool) -> str | None:
    """The cell's GPU kind (D122 addendum item 8), or None without the key."""
    g = spec_of(exam)
    if g is None:
        return None
    u = frac(g["salt"], cell_key(scenario, seed, rep, l2_on))
    lo = 0.0
    for name in sorted(g.get("share") or {}):
        hi = lo + float(g["share"][name])
        if lo <= u < hi:
            return name
        lo = hi
    return g["default"]


def kind_of_spec(exam: dict | None, spec: dict, l2_on: bool) -> str | None:
    """A lanes cell spec's kind (scenario, seed, rep: stage/round.py cells_for)."""
    return kind_of_cell(exam, str(spec["scenario"]), int(spec["seed"]), int(spec.get("rep") or 0), bool(l2_on))


def kind_of_type(exam: dict | None, instance_type: str | None) -> str | None:
    """The kind an instance type belongs to (None: no key, or a type of no kind: such a box takes no scored cell)."""
    g = spec_of(exam)
    if g is None or not instance_type:
        return None
    for name, k in g["kinds"].items():
        if instance_type in k["types"]:
            return name
    return None


def model_of_kind(exam: dict | None, kind: str) -> str | None:
    g = spec_of(exam)
    return None if g is None else str(g["kinds"][kind]["model"])


def rehearsal_kind(exam: dict | None, night: int | None) -> str | None:
    """Night k's rehearsal kind (both legs and the shared baseline cache): the kind whose `rehearsal` list holds k, else
    the default; None without the key. Fixed by night index, the same for every arm."""
    g = spec_of(exam)
    if g is None:
        return None
    k = int(night or 0)
    for name, idx in (g.get("rehearsal") or {}).items():
        if k in idx:
            return name
    return g["default"]


def gpu_matches(exam: dict | None, kind: str, gpu: str | None) -> bool:
    """Does a row's recorded GPU (the box's nvidia-smi name, or its instance type when that is all it has) belong to
    `kind`? Model names compare case-insensitively with surrounding space ignored."""
    g = spec_of(exam)
    if g is None or not gpu:
        return False
    k = g["kinds"][kind]
    return gpu.strip().lower() == str(k["model"]).strip().lower() or gpu.strip() in k["types"]
