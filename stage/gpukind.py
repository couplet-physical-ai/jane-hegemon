"""D122 addendum item 8 (exam key `gpu_kinds`, lineage 11+; worker era2-l11-gate): scored cells on two GPU kinds by a
fixed map, the same for every arm.

    "gpu_kinds": {
      "kinds": {"4500": {"types": ["g7.8xlarge"], "model": "NVIDIA RTX PRO 4500 Blackwell Server Edition"},
                "6000": {"types": ["g7e.4xlarge"], "model": "NVIDIA RTX PRO 6000 Blackwell Server Edition"}},
      "default": "4500",
      "share": {"6000": 0.10},                 # fraction of scored cells mapped to that kind (fixed at the freeze)
      "salt": "lineage-11",                    # fixed at the freeze
      "rehearsal": {},                        # night indexes whose rehearsals (both legs) run on a kind; others default
      "max_wait_min": 120,                    # no box of a kind alive/preparing/launching this long: alert, keep waiting
      "void_after_min": 720                   # ... this long: its waiting cells end "gpu kind unavailable" (D113's 90 %)
    }

Rulings (era2-l11-gate-fix, Nov 24): lineage 11's rehearsals all run on the default kind (`rehearsal: {}`): when the
exam's arms have different night counts (`night_counts`), a non-empty `rehearsal` map is refused, because no index set
gives every arm the same number of nights rehearsed on each kind (D122 addendum item 4). The lanes scheduler reads the
map from the JOB (`gpu_kinds`, put there by stage/round.py exam_job_keys from the lineage exam it labels and caches
with: `job_keys` / `of_job` below), never from stage/exam.py's pack/exam.json (lineage 1's; review item 9).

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
    counts = (exam or {}).get("night_counts")
    if idx and isinstance(counts, dict) and len({v for v in counts.values()}) > 1:
        raise ValueError("exam gpu_kinds.rehearsal must be {} when the arms have different night counts (night_counts): "
                         "no night index set gives every arm the same number of nights rehearsed on each kind "
                         "(D122 addendum item 4; ruling: lineage 11 rehearses on the default kind only)")
    for name in ("max_wait_min", "void_after_min"):
        mw = g.get(name)
        if mw is not None and (isinstance(mw, bool) or not isinstance(mw, (int, float)) or not mw > 0):
            raise ValueError(f"exam gpu_kinds.{name} must be a number of minutes > 0")
    if float(g.get("void_after_min") or DEFAULT_VOID_AFTER_MIN) <= float(g.get("max_wait_min") or DEFAULT_MAX_WAIT_MIN):
        raise ValueError("exam gpu_kinds.void_after_min must be longer than max_wait_min (the alert comes first)")
    return g


DEFAULT_MAX_WAIT_MIN = 120    # see max_wait_s
DEFAULT_VOID_AFTER_MIN = 720  # see void_after_s


def max_wait_s(exam: dict | None) -> float | None:
    """The ALERT of a missing kind (Hegemon's ruling, Nov 24 23:40Z; replaces "ends as gpu kind unavailable after
    max_wait_min"): the wait clock of a kind runs only while NO box of that kind is alive, preparing or launching (and
    scored cells of it wait); at this many seconds the scheduler raises an alert (event `gpu-kind-unavailable` {alert,
    waiting}, runs/<lineage>/GPU-KIND-WAITING) and KEEPS WAITING: no cell ends and none moves to the other kind. Default
    120 min: a lost box's relaunch, lab prepare and bundle sync fit in it. None without the key."""
    g = spec_of(exam)
    if g is None:
        return None
    return 60.0 * float(g.get("max_wait_min") or DEFAULT_MAX_WAIT_MIN)


def void_after_s(exam: dict | None) -> float | None:
    """The end of a missing kind's wait (`gpu_kinds.void_after_min`, default 720): no D113 deadline covers a waiting shift
    (D113 rule 3/9's 6 h, pack/repeatgate.ts REPEAT_BOUND_MS, starts only after every candidate's round has finished, and a
    round whose cells wait never finishes), so after this much time with no box of the kind alive, preparing or launching
    the shift ends its waiting cells as invalid "gpu kind unavailable" and D113's 90 % rule decides (void). Only while
    another kind still has a box alive (a whole-fleet outage ends nothing). None without the key."""
    g = spec_of(exam)
    if g is None:
        return None
    return 60.0 * float(g.get("void_after_min") or DEFAULT_VOID_AFTER_MIN)


def job_keys(exam: dict | None) -> dict:
    """The lane-job keys of the lineage exam (stage/round.py exam_job_keys): {"gpu_kinds": block} with the key, {} without
    (the job is then unchanged). The scheduler reads the map from the job it runs (of_job), so the kinds it routes by are
    the ones round.py labels rehearsals and names caches with: the same exam, one source."""
    g = spec_of(exam)
    return {"gpu_kinds": g} if g is not None else {}


def of_job(job: dict | None) -> dict | None:
    """The exam view a lane job carries ({"gpu_kinds": ...}) or None (no key: nothing routes)."""
    g = (job or {}).get("gpu_kinds")
    if g is None:
        return None
    ex = {"gpu_kinds": g}
    spec_of(ex)   # a malformed block fails closed here too
    return ex


def box_kind(exam: dict | None, instance_type: str | None, gpu: str | None) -> tuple[str | None, str | None]:
    """(kind, problem) of a box: its kind by instance type; a box whose GPU model string (nvidia-smi name, READY.json
    `gpu`) is not that kind's model is refused (kind None, the problem said). A box with no recorded model keeps its
    type's kind (rows it scores are still checked one by one, lanes.JobRun._scored). (None, None) without the key or for
    a type of no kind (such a box takes no scored cell)."""
    k = kind_of_type(exam, instance_type)
    if k is None:
        return None, None
    if gpu and gpu.strip() and gpu.strip() != str(instance_type) and not gpu_matches(exam, k, gpu):
        return None, (f"GPU model {gpu.strip()!r} is not kind {k}'s ({model_of_kind(exam, k)}) that its instance type "
                      f"{instance_type} claims")
    return k, None


GPU_NAME_CMD = "timeout 20 nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -1"


def box_row(exam: dict, name: str, instance_type: str | None, gpu: str | None) -> dict:
    """stage/conformance.py's row for one box (D114 rule 4 generalised, D122 addendum item 2): its GPU model is the kind
    its instance type, and so its lanes, claim. ok False (refused) on a mismatch or an unreadable model; ok None (a
    warning) for a type of no kind, which takes no scored cell anyway."""
    key = "GPU model is the kind its lanes claim (gpu_kinds)"
    k = kind_of_type(exam, instance_type)
    if k is None:
        return {"where": name, "key": key, "want": "an instance type of a gpu_kinds kind", "have": instance_type, "ok": None}
    want = model_of_kind(exam, k)
    if not gpu or not gpu.strip():
        return {"where": name, "key": key, "want": want, "have": "no nvidia-smi name", "ok": False}
    kk, why = box_kind(exam, instance_type, gpu)
    return {"where": name, "key": key, "want": want, "have": gpu.strip(), "ok": kk == k and why is None}


def box_rows(boxes: list[dict], exam: dict) -> list[dict]:
    """One bounded probe per box (nvidia-smi name), only with the key (stage/conformance.py check)."""
    from stage import box as B  # noqa: PLC0415
    rows = []
    for b in boxes:
        name = b.get("name") or b.get("id") or "?"
        try:
            bx = B.Box(id=b["id"], ip=b.get("ip") or b.get("public_ip") or b.get("private_ip") or "", name=b.get("name") or "",
                       region=b.get("region") or "")
            rc, out, _err = B.bash(bx, GPU_NAME_CMD, 40)
            gpu = out.strip().splitlines()[0] if rc == 0 and out.strip() else None
        except Exception as e:  # noqa: BLE001 - an unreadable box is refused (fail closed)
            gpu = None
            name = f"{name} ({e!r}"[:120] + ")"
        rows.append(box_row(exam, name, b.get("type"), gpu))
    return rows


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
