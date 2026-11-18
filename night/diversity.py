"""How varied a set of training examples is: one number per axis, and one for the pictures.

    effective_number(counts)            how many equally common groups give the same variety (Hill number q=1):
                                        exp(-sum p_i ln p_i) over the groups' shares p_i. k equal groups -> k;
                                        one group -> 1; a few dominant groups pull it down toward 1.
    vendi(vectors, center=False)        the same idea over pairwise cosine similarity instead of labels: exp of
                                        the entropy of the eigenvalues of K/n, K[i, j] = cos(x_i, x_j).
                                        n identical vectors -> 1; n orthonormal vectors -> n.
    rebalance(items, axis, max_share)   a subsample in which no value of `axis` holds more than `max_share` of the
                                        items: fewer, more varied examples rather than more of the same.
    measure(items, axes, vectors=None)  all of it at once -> {"n", "axes": {axis: {...}}, "vendi": {...}}

Items are dicts (or anything `axis` can read: an attribute name, a dict key or a function). An item whose value on an
axis is a list (a task that needs two actions) counts once under each of its values, and the shares are normalised
over all those counts. Items without a value on an axis are left out of that axis.

Why both: a set can cover many labels yet look the same in every picture (one bench, one light), or look varied
while every example shows the same action. A model fit on pictures of one place mostly learns the place, not the
action, so it can be confidently wrong in a new one. Label counts say what was covered; the picture number says
how different the examples really look to an image model. Only numbers from the same image model compare.

Plain Python except `vendi` (numpy). Standalone: copy the file next to a script and `import diversity`.
"""
from __future__ import annotations

import math
import random
from collections import Counter
from typing import Any, Callable, Iterable, Mapping, Sequence

__all__ = ["effective_number", "shares", "axis_counts", "vendi", "rebalance", "measure", "label"]


# ------------------------------------------------------------------------------------------------ labels
def _getter(axis: str | Callable[[Any], Any]) -> Callable[[Any], Any]:
    if callable(axis):
        return axis

    def get(item):
        if isinstance(item, Mapping):
            return item.get(axis)
        return getattr(item, axis, None)
    return get


def label(value: Any) -> Any:
    """A hashable group label (lists and dicts become tuples)."""
    if isinstance(value, Mapping):
        return tuple(sorted((k, label(v)) for k, v in value.items()))
    if isinstance(value, (list, tuple, set, frozenset)):
        return tuple(label(v) for v in value)
    return value


def _values(value: Any) -> list:
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple, set, frozenset)):
        return [label(v) for v in value if v is not None and v != ""]
    return [label(value)]


def axis_counts(items: Iterable[Any], axis: str | Callable[[Any], Any], weight: str | Callable[[Any], float] | None = None
                ) -> Counter:
    """-> Counter {group: total weight} over the items (a list value counts under each of its groups)."""
    get = _getter(axis)
    wget = _getter(weight) if weight is not None else None
    c: Counter = Counter()
    for it in items:
        w = 1.0 if wget is None else float(wget(it) or 0.0)
        for v in _values(get(it)):
            c[v] += w
    return c


# ------------------------------------------------------------------------------------------------ effective number
def shares(counts: Mapping[Any, float] | Iterable[float]) -> list[float]:
    """Counts -> shares summing to 1 (zero and negative counts dropped)."""
    vals = list(counts.values()) if isinstance(counts, Mapping) else list(counts)
    vals = [float(v) for v in vals if v is not None and float(v) > 0]
    tot = sum(vals)
    return [v / tot for v in vals] if tot > 0 else []


def effective_number(counts: Mapping[Any, float] | Iterable[float]) -> float:
    """Hill number of order 1: exp(Shannon entropy of the shares). {} -> 0.0; one group -> 1.0; k equal -> k."""
    p = shares(counts)
    if not p:
        return 0.0
    return float(math.exp(-sum(x * math.log(x) for x in p if x > 0)))


# ------------------------------------------------------------------------------------------------ Vendi
def vendi(vectors: Sequence[Sequence[float]], center: bool = False) -> float:
    """Vendi score of a set of vectors under the cosine-similarity kernel: exp(-sum l_i ln l_i), l = eigenvalues of
    K/n with K[i, j] = cos(x_i, x_j). Between 1 (all alike) and n (all orthogonal). `center=True` subtracts the mean
    vector first (image-model features share a large common direction; without centring every pair looks alike).
    Zero vectors (after centring) are left out. Computed through the d x d matrix when d < n (same eigenvalues).
    Uses numpy when it is installed; without it, a plain-Python path for small sets (n or d up to a few hundred)."""
    try:
        import numpy as np
    except ImportError:
        return _vendi_py(vectors, center)
    x = np.asarray(vectors, dtype=np.float64)
    if x.ndim != 2 or x.shape[0] == 0:
        return 0.0
    if center:
        x = x - x.mean(axis=0, keepdims=True)
    norms = np.linalg.norm(x, axis=1)
    x = x[norms > 1e-12] / norms[norms > 1e-12, None]
    n = x.shape[0]
    if n == 0:
        return 0.0
    gram = (x.T @ x) if x.shape[1] < n else (x @ x.T)
    lam = np.linalg.eigvalsh(gram / n)
    lam = lam[lam > 1e-12]
    lam = lam / lam.sum()
    return float(np.exp(-np.sum(lam * np.log(lam))))


def _vendi_py(vectors: Sequence[Sequence[float]], center: bool) -> float:
    x = [[float(v) for v in row] for row in vectors]
    if not x:
        return 0.0
    d = len(x[0])
    if center:
        mu = [sum(r[j] for r in x) / len(x) for j in range(d)]
        x = [[r[j] - mu[j] for j in range(d)] for r in x]
    rows = []
    for r in x:
        nr = math.sqrt(sum(v * v for v in r))
        if nr > 1e-12:
            rows.append([v / nr for v in r])
    n = len(rows)
    if n == 0:
        return 0.0
    if d < n:
        gram = [[sum(r[i] * r[j] for r in rows) / n for j in range(d)] for i in range(d)]
    else:
        gram = [[sum(a * b for a, b in zip(rows[i], rows[j])) / n for j in range(n)] for i in range(n)]
    lam = [v for v in _eigvalsh_py(gram) if v > 1e-12]
    tot = sum(lam)
    return float(math.exp(-sum((v / tot) * math.log(v / tot) for v in lam)))


def _eigvalsh_py(a: list[list[float]], sweeps: int = 100) -> list[float]:
    """Eigenvalues of a symmetric matrix (cyclic Jacobi rotations)."""
    a = [row[:] for row in a]
    n = len(a)
    for _ in range(sweeps):
        off = sum(a[i][j] ** 2 for i in range(n) for j in range(n) if i != j)
        if off < 1e-22:
            break
        for p in range(n - 1):
            for q in range(p + 1, n):
                if abs(a[p][q]) < 1e-300:
                    continue
                theta = (a[q][q] - a[p][p]) / (2 * a[p][q])
                t = (1 if theta >= 0 else -1) / (abs(theta) + math.sqrt(theta * theta + 1))
                c = 1 / math.sqrt(t * t + 1)
                s = t * c
                for k in range(n):
                    akp, akq = a[k][p], a[k][q]
                    a[k][p], a[k][q] = c * akp - s * akq, s * akp + c * akq
                for k in range(n):
                    apk, aqk = a[p][k], a[q][k]
                    a[p][k], a[q][k] = c * apk - s * aqk, s * apk + c * aqk
    return [a[i][i] for i in range(n)]


# ------------------------------------------------------------------------------------------------ rebalance
def rebalance(items: Sequence[Any], axis: str | Callable[[Any], Any], max_share: float, rng: int | random.Random = 0
              ) -> list:
    """The largest subsample in which no group of `axis` holds more than `max_share` of the kept items: big groups are
    cut down, small ones kept whole (fewer, more varied examples rather than more of the same). The order of the
    input is kept; which members of a big group stay is a fixed draw (`rng`: an int or a random.Random).

    When there are fewer groups than 1/max_share, no subsample can meet it: the groups are then evened out (each
    kept to the size of the smallest). Items without a value on the axis are dropped; a list value is one group."""
    if not 0 < max_share <= 1:
        raise ValueError(f"max_share {max_share!r}: want 0 < max_share <= 1")
    get = _getter(axis)
    groups: dict[Any, list[int]] = {}
    for i, it in enumerate(items):
        v = get(it)
        if v is None or v == "":
            continue
        groups.setdefault(label(v), []).append(i)
    if not groups:
        return []
    sizes = {g: len(ix) for g, ix in groups.items()}
    total = sum(sizes.values())
    if len(groups) * max_share < 1 - 1e-12:      # cannot be met: even the groups out
        cap = min(sizes.values())
        keep = {g: cap for g in groups}
    else:
        keep = None
        for n in range(total, 0, -1):            # the largest n with sum(min(size, floor(s n))) >= n
            cap = math.floor(max_share * n + 1e-9)
            k = {g: min(s, cap) for g, s in sizes.items()}
            if sum(k.values()) >= n:
                for _ in range(sum(k.values()) - n):   # trim the largest group, one item at a time
                    g = max(k, key=lambda g: (k[g], str(g)))
                    k[g] -= 1
                keep = k
                break
        if keep is None:
            return []
    r = rng if isinstance(rng, random.Random) else random.Random(rng)
    chosen: set[int] = set()
    for g in sorted(groups, key=str):
        ix = groups[g]
        chosen.update(ix if keep[g] >= len(ix) else r.sample(ix, keep[g]))
    return [items[i] for i in sorted(chosen)]


# ------------------------------------------------------------------------------------------------ all at once
def summary(counts: Mapping[Any, float]) -> dict:
    """{"effective", "distinct", "total", "largest": [group, share]} for one axis's counts."""
    p = shares(counts)
    if not p:
        return {"effective": 0.0, "distinct": 0, "total": 0.0, "largest": None}
    g, c = max(((g, c) for g, c in counts.items() if c > 0), key=lambda gc: (gc[1], str(gc[0])))
    tot = sum(c for c in counts.values() if c > 0)
    return {"effective": round(effective_number(counts), 3), "distinct": len(p), "total": round(tot, 3),
            "largest": [g if isinstance(g, (str, int, float)) else str(g), round(c / tot, 3)]}


def measure(items: Sequence[Any], axes: Mapping[str, str | Callable[[Any], Any]] | Sequence[str],
            vectors: Sequence[Sequence[float]] | None = None, center: bool = True,
            weight: str | Callable[[Any], float] | None = None) -> dict:
    """-> {"n": items, "axes": {name: summary}, "vendi": {"score", "n", "center"} or None}. `axes` maps a name to what
    to read (a key, an attribute or a function), or lists keys. `vectors`: one image-model vector per picture."""
    ax = dict(axes) if isinstance(axes, Mapping) else {a: a for a in axes}
    out = {"n": len(items), "axes": {name: summary(axis_counts(items, a, weight)) for name, a in ax.items()},
           "vendi": None}
    if vectors is not None:
        out["vendi"] = {"score": round(vendi(vectors, center=center), 3), "n": len(vectors), "center": bool(center)}
    return out
