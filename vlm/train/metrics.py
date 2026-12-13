"""The look skill's offline-eval metrics (D61): pure Python, no numpy (tests run in the stdlib-only CI image).

Every function takes parallel lists: `truth` (the target's argmax choice), `pred` (the model's choice), `conf` (the
model's probability of its choice) and, for AUROC, `score` (the model's probability of the positive choice).
"""
from __future__ import annotations

ECE_BINS = 10
PRECISION = 0.95
ENABLE_MIN_N = 10       # a question needs at least this many held-back rows before it can be enabled
ENABLE_MIN_CLASS = 5        # a question is enabled only if its held-back truth has >= 2 classes of >= this many rows


def argmax(d: dict) -> str:
    """The key with the largest value (ties: the first in insertion order)."""
    best = None
    for k, v in d.items():
        if best is None or v > d[best]:
            best = k
    return best


def accuracy(truth, pred) -> float | None:
    return sum(t == p for t, p in zip(truth, pred)) / len(truth) if truth else None


def balanced_accuracy(truth, pred) -> float | None:
    """Mean over the classes present in `truth` of their recall."""
    classes = sorted(set(truth))
    if not classes:
        return None
    rec = []
    for c in classes:
        idx = [i for i, t in enumerate(truth) if t == c]
        rec.append(sum(pred[i] == c for i in idx) / len(idx))
    return sum(rec) / len(rec)


def auroc(pos, score) -> float | None:
    """Area under the ROC curve (Mann-Whitney U, ties count half). pos: list of bool. None if one class is missing."""
    P = [s for s, y in zip(score, pos) if y]
    N = [s for s, y in zip(score, pos) if not y]
    if not P or not N:
        return None
    # rank-based: O(n log n)
    allv = sorted([(s, 1) for s in P] + [(s, 0) for s in N])
    ranks = [0.0] * len(allv)
    i = 0
    while i < len(allv):
        j = i
        while j + 1 < len(allv) and allv[j + 1][0] == allv[i][0]:
            j += 1
        r = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[k] = r
        i = j + 1
    rp = sum(r for r, (_, y) in zip(ranks, allv) if y)
    return (rp - len(P) * (len(P) + 1) / 2) / (len(P) * len(N))


def ece(truth, pred, conf, bins: int = ECE_BINS) -> float | None:
    """Expected calibration error: bins of equal width over the confidence in [0, 1]; sum of |accuracy - mean
    confidence| weighted by the bin's share. A confidence of exactly 1 falls in the last bin."""
    n = len(truth)
    if not n:
        return None
    tot = 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        idx = [i for i, c in enumerate(conf) if (lo <= c < hi) or (b == bins - 1 and c >= hi)]
        if idx:
            acc = sum(truth[i] == pred[i] for i in idx) / len(idx)
            mc = sum(conf[i] for i in idx) / len(idx)
            tot += abs(acc - mc) * len(idx) / n
    return tot


def coverage_at_precision(truth, pred, conf, precision: float = PRECISION) -> float:
    """The largest share of rows the model can settle (most confident first) with precision >= `precision`: the
    largest k with accuracy(top-k by confidence) >= precision, over n. Ties in confidence are taken together."""
    n = len(truth)
    if not n:
        return 0.0
    order = sorted(range(n), key=lambda i: -conf[i])
    best, ok, i = 0, 0, 0
    while i < n:
        j = i
        while j + 1 < n and conf[order[j + 1]] == conf[order[i]]:
            j += 1
        ok += sum(truth[order[k]] == pred[order[k]] for k in range(i, j + 1))
        if ok / (j + 1) >= precision:
            best = j + 1
        i = j + 1
    return best / n


def at_min_p(truth, pred, conf, min_p: float) -> dict:
    """The share of rows answered at p >= min_p and their agreement with the truth."""
    idx = [i for i, c in enumerate(conf) if c >= min_p]
    return {"share": len(idx) / len(truth) if truth else 0.0,
            "agreement": (sum(truth[i] == pred[i] for i in idx) / len(idx)) if idx else None}


def table(rows, min_p: float, positive: str | None = None) -> dict:
    """rows: [{"truth", "pred", "conf", "score"}] of one question -> its metrics. `positive` = the positive choice of a
    binary question (AUROC over `score` = p(positive))."""
    truth = [r["truth"] for r in rows]
    pred = [r["pred"] for r in rows]
    conf = [r["conf"] for r in rows]
    out = {"n": len(rows), "agreement": accuracy(truth, pred), "balanced_accuracy": balanced_accuracy(truth, pred),
           "ece": ece(truth, pred, conf), "coverage_at_95": coverage_at_precision(truth, pred, conf),
           "at_min_p": at_min_p(truth, pred, conf, min_p),
           "truth_counts": {c: truth.count(c) for c in sorted(set(truth))}}
    if positive is not None:
        out["auroc"] = auroc([t == positive for t in truth], [r["score"] for r in rows])
    return out


def enabled(tuned: dict, base: dict, min_n: int = ENABLE_MIN_N) -> list[str]:
    """The questions on which the tuned model beats the base: more held-back rows than min_n, at least two
    truth classes of >= ENABLE_MIN_CLASS rows each, a higher balanced accuracy and no lower coverage at 95 % precision. tuned/base: {q: table(...)}."""
    out = []
    for q in sorted(tuned):
        t, b = tuned[q], base.get(q) or {}
        if t.get("n", 0) < min_n or t.get("balanced_accuracy") is None:
            continue
        tc = t.get("truth_counts") or {}
        if sum(1 for v in tc.values() if v >= ENABLE_MIN_CLASS) < 2:   # one class only: balanced accuracy says nothing
            continue
        if t["balanced_accuracy"] > (b.get("balanced_accuracy") or 0.0) and \
                t.get("coverage_at_95", 0.0) >= b.get("coverage_at_95", 0.0):
            out.append(q)
    return out
