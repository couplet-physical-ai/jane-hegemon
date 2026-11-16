"""The Veil's shared core: the forbidden vocabulary, the lint and the known-leak scrubs.

Used on both sides of the Veil: box-side (floor/ realtime requests) and devbox-side (night/ workspace builder,
the canary, the pack's candidate lint). Stdlib only; safe to ship to a lane box.

    from veil.core import lint, scrub_text, scrub_obj, Violation
    lint("the episode ended")            -> [Violation(word="episode", ...)]
    scrub_text("withheld:T1.retry: no ball found")  -> "no ball found"
    scrub_obj({"failure": "...", "withheld_branch": [...], "sim_t": 3.2})  -> dict without the leaking keys

Rules (docs/concepts/veil.md): map, scrub, lint, fail closed. The vocabulary is tighten-only
(veil/vocabulary.txt); exceptions are path + phrase lines in veil/allow.txt.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
VOCAB = HERE / "vocabulary.txt"
ALLOW = HERE / "allow.txt"


@dataclass(frozen=True)
class Violation:
    word: str
    line: int
    where: str = ""

    def __str__(self) -> str:  # pragma: no cover - formatting only
        return f"{self.where}:{self.line}: {self.word}"


@lru_cache(maxsize=4)
def patterns(vocab: str = str(VOCAB)) -> list[re.Pattern]:
    out = []
    for line in Path(vocab).read_text().splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        # vocabulary.txt is GNU ERE with \b; Python re understands the same subset used there
        out.append(re.compile(s, re.IGNORECASE))
    return out


@lru_cache(maxsize=4)
def allow_rules(allow: str = str(ALLOW)) -> list[tuple[str, str]]:
    rules = []
    p = Path(allow)
    if not p.exists():
        return rules
    for line in p.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#") or "\t" not in line:
            continue
        prefix, phrase = line.split("\t", 1)
        if phrase.strip():
            rules.append((prefix, phrase.strip()))
    return rules


def lint(text: str, where: str = "", allow_prefix: str | None = None) -> list[Violation]:
    """Every forbidden-vocabulary hit in `text`. `allow_prefix` = the repo-relative path the text will live at; the
    allow-list phrases for that path are blanked first (the same rule as scripts/veil-lint.sh)."""
    if allow_prefix is not None:
        for prefix, phrase in allow_rules():
            if allow_prefix.startswith(prefix):
                text = re.sub(re.escape(phrase), "", text, flags=re.IGNORECASE)
    hits: list[Violation] = []
    for i, line in enumerate(text.splitlines() or [text], start=1):
        for p in patterns():
            for m in p.finditer(line):
                hits.append(Violation(word=m.group(0), line=i, where=where))
    return hits


def clean(text: str, **kw) -> bool:
    return not lint(text, **kw)


# ---------------------------------------------------------------------------------------------------- scrubs
# Known runtime leaks (docs/concepts/veil.md, leak list R1-R5, A1-A2, C2-C3). Scrubs are deterministic text rewrites.
_WITHHELD_PREFIX = re.compile(r"withheld:[\w.\-]+:\s*", re.IGNORECASE)
_THERMAL = re.compile(r"heating:\s*thermal model x[\d.]+\s*\([^)]*\)", re.IGNORECASE)
_TIME_SCALE = re.compile(r"\(?\s*1 s = [\d.]+ min\s*\)?", re.IGNORECASE)
LEAK_KEYS = frozenset({"withheld_branch", "withheld", "withheld_fired", "sim_t", "sim_s", "seed", "condition",
                       "success_referee", "success_referee_strict", "failure_mode_referee", "chaos", "suite",
                       "family", "pool", "round", "dir", "dev"})


def scrub_text(s: str) -> str:
    """Strip the known leak patterns from one string (failure reasons, captions, notes)."""
    if not s:
        return s
    s = _WITHHELD_PREFIX.sub("", s)
    s = _THERMAL.sub("heating", s)
    s = _TIME_SCALE.sub("", s)
    return s


def scrub_obj(obj, drop_keys: frozenset = LEAK_KEYS):
    """Recursively drop leaking keys and scrub every string. Returns a new object."""
    if isinstance(obj, dict):
        return {k: scrub_obj(v, drop_keys) for k, v in obj.items() if k not in drop_keys}
    if isinstance(obj, list):
        return [scrub_obj(v, drop_keys) for v in obj]
    if isinstance(obj, tuple):
        return tuple(scrub_obj(v, drop_keys) for v in obj)
    if isinstance(obj, str):
        return scrub_text(obj)
    return obj


def lint_obj(obj, where: str = "") -> list[Violation]:
    """Lint the JSON rendering of an object (keys and values)."""
    return lint(json.dumps(obj, default=str, ensure_ascii=False), where=where)


class VeilError(RuntimeError):
    """Raised when a Jane-facing byte would carry forbidden vocabulary (fail closed)."""


def ensure_clean(text: str, where: str = "", allow_prefix: str | None = None) -> str:
    hits = lint(text, where=where, allow_prefix=allow_prefix)
    if hits:
        raise VeilError(f"veil: {len(hits)} forbidden word(s) in {where or 'text'}: "
                        + ", ".join(sorted({h.word.lower() for h in hits}))[:300])
    return text


def shift_slot(work_order: str, benches: int = 4, first: str = "07:00", slots: int = 27, slot_min: int = 20) -> tuple[int, str]:
    """Where and when a work order runs, stable per work-order id: (bench 1..benches, start "HH:MM" from `first` in
    `slot_min` steps). Shared by the day (floor/realtime) and the night (veil/logs) so they never contradict."""
    import hashlib

    h = int(hashlib.sha256(str(work_order).encode()).hexdigest()[:8], 16)
    h0, m0 = (int(x) for x in first.split(":"))
    m = h0 * 60 + m0 + (h // benches % slots) * slot_min
    return 1 + h % benches, f"{m // 60:02d}:{m % 60:02d}"

