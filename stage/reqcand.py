"""The exam key `required_candidate` at conformance (D134 item …; Hegemon fills the number): a hand-written, frozen
harness change put into one generation as a required draft (lineage 12: the force bet's generation-1 candidate,
research/L12/candidate). The pack (pack/reqcand.ts, pack/pack.ts requiredCandidateLoad / requiredCandidateDraft) puts it
in and refuses it; this is the same verification as a conformance row, so a lineage whose key does not match its frozen
directory is not started.

    "required_candidate": {"gen": 1, "dir": "research/L12/candidate", "sha256": "<combined sha256>", "insert": "INSERT.md"}

- dir: relative = under JH_ROOT (default /data/jane-hegemon), as pack/reqcand.ts requiredCandidateDir.
- SHA256SUMS lists the frozen files; each must match its line; sha256 of their bytes concatenated in that order is the
  combined sha256 (FROZEN.txt), which must equal `sha256`; `insert` is one of them.
- It rides with D122's one tested slot: null_candidate.from_gen <= gen, candidates_tested 1; and the lineage must reach
  its generation (era2_step.end_after_gen, when present, >= gen).
Nothing here runs without the key (lineages 1-11).

    python3 -m stage.reqcand pack/exams/lineage-12.json      # [] / the problems, exit 0 / 1
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

FIELDS = ("gen", "dir", "sha256", "insert")


def key_of(exam: dict) -> dict | None:
    """The key as the pack reads it (None without it). Raises ValueError on a malformed key (pack: does not load)."""
    k = exam.get("required_candidate")
    if k is None:
        return None
    if not isinstance(k, dict):
        raise ValueError("required_candidate: want an object {gen, dir, sha256, insert}")
    extra = [x for x in k if x not in FIELDS]
    if extra:
        raise ValueError(f"required_candidate: unknown field(s) {', '.join(extra)} (the key is {{gen, dir, sha256, insert}})")
    g = k.get("gen")
    if isinstance(g, bool) or not isinstance(g, int) or g < 1:
        raise ValueError(f"required_candidate.gen {g!r}: want an integer >= 1")
    if not isinstance(k.get("dir"), str) or not k["dir"].strip():
        raise ValueError(f"required_candidate.dir {k.get('dir')!r}: want the frozen directory")
    if not isinstance(k.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", k["sha256"]):
        raise ValueError(f"required_candidate.sha256 {k.get('sha256')!r}: want the combined sha256 (64 lower-case hex)")
    ins = k.get("insert")
    if not isinstance(ins, str) or not ins.strip() or "/" in ins or "\\" in ins:
        raise ValueError(f"required_candidate.insert {ins!r}: want a file name in the frozen directory")
    return dict(k)


def cand_dir(key: dict, root: str | os.PathLike | None = None) -> Path:
    d = Path(key["dir"])
    if d.is_absolute():
        return d.resolve()
    return (Path(root or os.environ.get("JH_ROOT", "/data/jane-hegemon")) / d).resolve()


def combined(d: Path) -> tuple[str, list[str], list[str]]:
    """-> (combined sha256, the SHA256SUMS order, problems): every SHA256SUMS line checked against its file."""
    sums = d / "SHA256SUMS"
    if not sums.is_file():
        return "", [], [f"{sums} is missing (the frozen files and their order)"]
    order: list[str] = []
    probs: list[str] = []
    h = hashlib.sha256()
    for i, line in enumerate(sums.read_text().split("\n"), 1):
        if not line.strip():
            continue
        m = re.fullmatch(r"([0-9a-f]{64}) [ *]([^/\\]+)", line)
        if not m:
            probs.append(f"SHA256SUMS line {i} is not '<sha256>  <file>'")
            continue
        want, name = m.groups()
        p = d / name
        if name in order:
            probs.append(f"SHA256SUMS lists {name} twice")
            continue
        if not p.is_file():
            probs.append(f"{name} (SHA256SUMS) is missing from {d}")
            continue
        b = p.read_bytes()
        got = hashlib.sha256(b).hexdigest()
        if got != want:
            probs.append(f"{name} has sha256 {got}, SHA256SUMS says {want}: the frozen text changed")
        order.append(name)
        h.update(b)
    if not order and not probs:
        probs.append("SHA256SUMS lists no file")
    return h.hexdigest(), order, probs


def problems(exam: dict, root: str | os.PathLike | None = None) -> list[str]:
    """[] when the key matches its frozen directory and its generation tests it against the null; else why not."""
    try:
        key = key_of(exam)
    except ValueError as e:
        return [str(e)]
    if key is None:
        return []
    out: list[str] = []
    nc = exam.get("null_candidate")
    nfrom = (nc or {}).get("from_gen", 1) if isinstance(nc, dict) else None
    if nfrom is None or not isinstance(nfrom, int) or nfrom > key["gen"]:
        out.append(f"generation {key['gen']} has no null candidate (null_candidate.from_gen {nfrom!r}): the required "
                   "candidate is tested against the null (D122)")
    if exam.get("candidates_tested") != 1:
        out.append(f"candidates_tested {exam.get('candidates_tested')!r}: want 1 (the required candidate takes the "
                   "generation's one tested slot, D122 item 2)")
    es = exam.get("era2_step")
    end = es.get("end_after_gen") if isinstance(es, dict) else None
    if isinstance(end, int) and not isinstance(end, bool) and end < key["gen"]:
        out.append(f"era2_step.end_after_gen {end} < required_candidate.gen {key['gen']}: the lineage ends before it")
    d = cand_dir(key, root)
    if not d.is_dir():
        return out + [f"the frozen directory {d} is missing"]
    sha, order, probs = combined(d)
    out += probs
    if order and not probs and sha != key["sha256"]:
        out.append(f"the combined sha256 of {' + '.join(order)} is {sha}, the exam key says {key['sha256']}")
    if order and key["insert"] not in order:
        out.append(f"insert {key['insert']} is not one of the frozen files ({', '.join(order)})")
    return out


def host_checks(exam: dict) -> list[tuple]:
    """(name, want, fn) rows for stage/conformance.py host_checks, only with the key."""
    if exam.get("required_candidate") is None:
        return []
    return [("required_candidate: the frozen directory matches the key (every SHA256SUMS line, the combined sha256, the "
             "insert file) and its generation tests it against the null (null_candidate, candidates_tested 1, "
             "era2_step reaches it) (D134)", [], lambda: problems(exam))]


if __name__ == "__main__":
    ex = json.loads(Path(sys.argv[1]).read_text())
    p = problems(ex)
    print(json.dumps(p, indent=1))
    sys.exit(1 if p else 0)
