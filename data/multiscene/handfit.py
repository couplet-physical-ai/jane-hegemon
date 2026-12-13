"""The hand checker's leave-scene-out test (D68): does Jane's r1 hand checker recipe, fit on more rooms, hold up in
a room it never saw?

    python3 -m data.multiscene.handfit features --set SET --out F.npz [--lab DIR] [--device cuda]
    python3 -m data.multiscene.handfit lso --set SET --feats F.npz --out lso.json [--r1-head hand_r1.json]

Recipe = the r1 checker's (learning/novel/judges.py train_hand): the frozen ImageNet ResNet-18 (r18, r18_prep: the top
frame, shorter side 224) and a logistic head (C 0.5, class_weight balanced, lbfgs), here on the set's ground truth
(`hand` yes / no) instead of Jev's answers. Models, all scored on the same rows:
- r1: the head Jane's library ships (models/hand_r1.json: 80 Jev positives from P4a);
- p4a: the recipe fit on the set's P4a rows of even train offsets (P4a only);
- ms-S: the recipe fit on those P4a rows + every other room's rows except scene type S (no scene above half the
  training rows: night.diversity.rebalance at 0.5 when one would be);
- ms-all: P4a + every room, scored on the P4a rows of odd offsets (does P4a lose anything?).
Test rows: every row of scene S (kit tasks of that scene type; for "lab bench" the kit lab-bench tasks, not P4a) and
the P4a rows of odd offsets. Metrics: AUROC, balanced accuracy at 0.5, recall and false-alarm rate at 0.5, and the r1
gate's band [0.05, 0.5): the share of rows answered confidently and the share answered confidently WRONG.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path

LAB = Path("/data/jane-hegemon/lab/cb81121")
BAND = (0.05, 0.5)


def rows_with_hand(rows: list[dict]) -> list[dict]:
    return [r for r in rows if (r.get("labels") or {}).get("hand") in ("yes", "no")]


def features(set_dir: Path, out: Path, lab: Path = LAB, device: str = "cpu", batch: int = 64, threads: int = 4) -> dict:
    import numpy as np
    import torch
    from PIL import Image

    sys.path.insert(0, str(lab))
    from learning.novel import judges as J  # noqa: PLC0415

    torch.set_num_threads(threads)
    rows = rows_with_hand([json.loads(x) for x in (Path(set_dir) / "rows.jsonl").read_text().splitlines() if x.strip()])
    net = J.r18(str(lab / "learning" / "novel" / "models" / "resnet18-f37072fd.pth")).to(device)
    F = []
    with torch.no_grad():
        for i in range(0, len(rows), batch):
            b = torch.cat([J.r18_prep(Image.open(Path(set_dir) / r["frames"]["top"]), 224) for r in rows[i:i + batch]])
            F.append(net(b.to(device)).float().cpu().numpy())
    F = np.concatenate(F) if F else np.zeros((0, 512), np.float32)
    np.savez_compressed(out, feats=F.astype(np.float32), ids=np.array([r["id"] for r in rows]))
    return {"rows": len(rows), "dim": int(F.shape[1]) if len(F) else 512}


def fit_logistic(X, y, C: float = 0.5, max_iter: int = 4000):
    """sklearn LogisticRegression(C, class_weight='balanced', lbfgs) when sklearn is there, else the same objective
    (0.5 |w|^2 + C sum_i s_i logloss_i, intercept unpenalised, s_i = n / (2 n_class)) by torch LBFGS."""
    import numpy as np
    try:
        from sklearn.linear_model import LogisticRegression
        clf = LogisticRegression(C=C, max_iter=max_iter, class_weight="balanced").fit(X, y)
        return clf.coef_[0].astype(np.float64), float(clf.intercept_[0])
    except ImportError:
        pass
    import torch
    Xt = torch.tensor(np.asarray(X, np.float64))
    yt = torch.tensor(np.asarray(y, np.float64))
    n, n1 = len(y), float(np.sum(y))
    s = torch.where(yt > 0.5, torch.tensor(n / (2 * max(n1, 1))), torch.tensor(n / (2 * max(n - n1, 1)))).double()
    w = torch.zeros(Xt.shape[1], dtype=torch.float64, requires_grad=True)
    b = torch.zeros(1, dtype=torch.float64, requires_grad=True)
    opt = torch.optim.LBFGS([w, b], lr=1, max_iter=max_iter, tolerance_grad=1e-7, tolerance_change=1e-10,
                            history_size=20, line_search_fn="strong_wolfe")

    def closure():
        opt.zero_grad()
        z = Xt @ w + b
        loss = 0.5 * (w * w).sum() + C * (s * torch.nn.functional.binary_cross_entropy_with_logits(z, yt, reduction="none")).sum()
        loss.backward()
        return loss
    opt.step(closure)
    return w.detach().numpy(), float(b.detach().numpy()[0])


def auroc(y, p) -> float | None:
    pos = [s for t, s in zip(y, p) if t]
    neg = [s for t, s in zip(y, p) if not t]
    if not pos or not neg:
        return None
    order = sorted([(s, 1) for s in pos] + [(s, 0) for s in neg])
    rank, i, rs = 0.0, 0, 0.0
    while i < len(order):          # average ranks over ties
        j = i
        while j < len(order) and order[j][0] == order[i][0]:
            j += 1
        r = (i + 1 + j) / 2.0
        rs += r * sum(1 for k in range(i, j) if order[k][1])
        i = j
    return round((rs - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)), 4)


def metrics(y, p) -> dict:
    y = [int(v) for v in y]
    n, npos = len(y), sum(y)
    pred = [int(s >= 0.5) for s in p]
    tp = sum(1 for t, q in zip(y, pred) if t and q)
    tn = sum(1 for t, q in zip(y, pred) if not t and not q)
    rec = tp / npos if npos else None
    spec = tn / (n - npos) if n - npos else None
    conf = [s < BAND[0] or s >= BAND[1] for s in p]
    cw = sum(1 for t, q, c in zip(y, pred, conf) if c and t != q)
    return {"n": n, "yes": npos, "auroc": auroc(y, p),
            "bal_acc": round((rec + spec) / 2, 4) if rec is not None and spec is not None else None,
            "recall": None if rec is None else round(rec, 4), "false_alarm": None if spec is None else round(1 - spec, 4),
            "confident": round(sum(conf) / n, 4) if n else None, "confident_wrong": round(cw / n, 4) if n else None}


def lso(set_dir: Path, feats: Path, out: Path | None = None, r1_head: Path | None = None) -> dict:
    import numpy as np

    from night import diversity as DV
    from . import P4A_OFFSETS

    rows = {r["id"]: r for r in rows_with_hand([json.loads(x) for x in (Path(set_dir) / "rows.jsonl").read_text()
                                                 .splitlines() if x.strip()])}
    z = np.load(feats)
    X = {i: v for i, v in zip(z["ids"].tolist(), z["feats"])}
    ids = [i for i in X if i in rows]

    def offset(r):
        return int(r["seed"]) % 20 if r["task"] == "P4a" else None
    p4a_tr = [i for i in ids if rows[i]["task"] == "P4a" and offset(rows[i]) % 2 == 0]
    p4a_te = [i for i in ids if rows[i]["task"] == "P4a" and offset(rows[i]) % 2 == 1]
    kit = [i for i in ids if rows[i]["task"] != "P4a"]
    scenes = sorted({rows[i]["scene"] for i in kit})

    def fit(train_ids):
        Xa = np.stack([X[i] for i in train_ids])
        ya = np.array([rows[i]["labels"]["hand"] == "yes" for i in train_ids], int)
        return fit_logistic(Xa, ya)

    def score(model, test_ids):
        w, b = model
        Xa = np.stack([X[i] for i in test_ids])
        p = 1 / (1 + np.exp(-(Xa @ w + b)))
        return metrics([rows[i]["labels"]["hand"] == "yes" for i in test_ids], p.tolist())

    def mix(train_ids, seed=0):
        items = [{"id": i, "scene": rows[i]["scene"]} for i in train_ids]
        sc = Counter(it["scene"] for it in items)
        if max(sc.values()) <= 0.5 * len(items):
            return train_ids, False
        return [it["id"] for it in DV.rebalance(items, "scene", 0.5, rng=seed)], True

    res = {"recipe": "r18 frozen ImageNet (lab judges.r18 / r18_prep 224, top frame) + logistic C 0.5 balanced",
           "band": list(BAND), "p4a_offsets": {"train": [o for o in P4A_OFFSETS if o % 2 == 0],
                                                "test": [o for o in P4A_OFFSETS if o % 2 == 1]},
           "rows": {"p4a_train": len(p4a_tr), "p4a_test": len(p4a_te), "kit": len(kit)},
           "scenes": {}, "models": {}}
    models = {}
    if r1_head and Path(r1_head).is_file():
        h = json.loads(Path(r1_head).read_text())
        models["r1"] = (np.asarray(h["coef"], float), float(h["intercept"]))
    models["p4a"] = fit(p4a_tr)
    tr_all, cut = mix(p4a_tr + kit)
    models["ms-all"] = fit(tr_all)
    res["models"]["ms-all"] = {"train_rows": len(tr_all), "rebalanced": cut}
    res["p4a_test"] = {name: score(m, p4a_te) for name, m in models.items()} if p4a_te else {}
    for s in scenes:
        te = [i for i in kit if rows[i]["scene"] == s]
        tr, cut = mix(p4a_tr + [i for i in kit if rows[i]["scene"] != s])
        m = fit(tr)
        ent = {"test_rows": len(te), "test_yes": sum(1 for i in te if rows[i]["labels"]["hand"] == "yes"),
               "tasks": sorted({rows[i]["task"] for i in te}), "train_rows": len(tr), "rebalanced": cut,
               "ms_held_out": score(m, te), "p4a": score(models["p4a"], te)}
        if "r1" in models:
            ent["r1"] = score(models["r1"], te)
        res["scenes"][s] = ent
    # one line per model over the unseen rooms (each room scored by the model that never saw it)
    agg = {}
    for key in ("ms_held_out", "p4a", "r1"):
        vals = [e[key] for e in res["scenes"].values() if key in e]
        if vals:
            agg[key] = {k: round(sum(v[k] for v in vals if v[k] is not None) / max(1, sum(1 for v in vals if v[k] is not None)), 4)
                        for k in ("auroc", "bal_acc", "recall", "false_alarm", "confident_wrong")}
    res["mean_over_unseen_scenes"] = agg
    if out:
        Path(out).write_text(json.dumps(res, indent=1, sort_keys=True) + "\n")
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m data.multiscene.handfit")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("features")
    f.add_argument("--set", required=True)
    f.add_argument("--out", required=True)
    f.add_argument("--lab", default=str(LAB))
    f.add_argument("--device", default="cpu")
    f.add_argument("--threads", type=int, default=4)
    s = sub.add_parser("lso")
    s.add_argument("--set", required=True)
    s.add_argument("--feats", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--r1-head", default="/data/jane-hegemon/libs/base-r1/models/hand_r1.json")
    a = ap.parse_args(argv)
    if a.cmd == "features":
        print(json.dumps(features(Path(a.set), Path(a.out), Path(a.lab), a.device, threads=a.threads)))
    else:
        r = lso(Path(a.set), Path(a.feats), Path(a.out), Path(a.r1_head))
        print(json.dumps(r["mean_over_unseen_scenes"], indent=1))
        print(json.dumps(r.get("p4a_test"), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
