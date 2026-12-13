"""The look skill's training/eval entry (D61, docs/concepts/vlm-skill.md): ONE script for the SageMaker managed training
job (script mode, the pinned Hugging Face PyTorch DLC, network isolation) and for our GPU box.

SageMaker (no arguments, or only the toolkit's `--<hyperparameter> value` pairs, which are ignored):
    channels  /opt/ml/input/data/base/<sha256>.tar      the pinned base (vlm/base.py: one dir `<name>/`, a HF snapshot)
              /opt/ml/input/data/dataset/dataset-<sha256>.tar   the dataset dir (train.jsonl, holdback.jsonl, images/)
              /opt/ml/input/data/adapter/<sha256>       (mode eval) the stored adapter tar (adapter/...; any name) or a dir
    hyperparameters (/opt/ml/input/config/hyperparameters.json, values may be JSON strings):
              config (the candidate's normalised vlm/config.json), mode (train|eval), deadline_s, min_p,
              base_sha256, dataset_sha256 [, seed]
    outputs   /opt/ml/model/{adapter/, metrics.json, evaluate.json, adapter.sha256 (sha256sum lines: <hex>  adapter/<f>)}
Box:
    python3 vlm/train/entry.py --base DIR --dataset DIR --out DIR --config FILE --mode train|eval --deadline-s N
                               [--adapter DIR] [--min-p P] [--seed N] [--limit N]

Recipe: LoRA (r, alpha, dropout from the config) on the language model's linear layers (`targets`: attn = the full-
and linear-attention projections, attn_mlp = also the MLPs), the vision tower frozen, the merger trainable when
`tune_connector`. Loss = cross-entropy of the soft target over the choice letters at the answer position (the softmax
over those letters only, as served), times the row's weight (x the config's source weight). AdamW, cosine with 3 %
warmup, `epochs` over the train rows, deterministic seed. At `deadline_s` after start training stops, the adapter is
saved, then the held-back rows are scored by the tuned model AND the untuned base (same prompt, adapter disabled).
Tarball channels are extracted safely (regular files and dirs only; no links, no absolute paths, no `..`).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
VENDOR = ROOT / "vendor"                    # pure-Python wheels the image may lack (peft, accelerate): a fallback
if VENDOR.is_dir() and str(VENDOR) not in sys.path:
    sys.path.append(str(VENDOR))

# The training image ships `tilelang`, whose Cython adapter fails to import there (`_xxsubinterpreters`, val1 job,
# Nov 18); flash-linear-attention imports it whenever it is installed. We only need fla's Triton kernels: hide it.
HIDDEN = tuple(m for m in os.environ.get("JH_VLM_HIDE_MODULES", "tilelang").split(",") if m)


class _Hide:
    """A meta-path finder that makes the HIDDEN modules look absent (ModuleNotFoundError, like a missing package)."""

    def find_spec(self, name, path=None, target=None):
        if any(name == m or name.startswith(m + ".") for m in HIDDEN):
            raise ModuleNotFoundError(f"No module named {name!r} (hidden by vlm/train/entry.py)", name=name)
        return None


if HIDDEN and not any(isinstance(f, _Hide) for f in sys.meta_path):
    sys.meta_path.insert(0, _Hide())

from vlm import key as K                    # noqa: E402
from vlm.train import metrics as M          # noqa: E402

SM = Path("/opt/ml")
HP_FILE = SM / "input/config/hyperparameters.json"
SEED = 61
WARMUP = 0.03
MICRO = int(os.environ.get("JH_VLM_MICRO", "8"))   # rows per forward pass (gradient accumulation up to `batch`)
LAT_CALLS, LAT_WARM = 50, 5
ATTN = ("q_proj", "k_proj", "v_proj", "o_proj", "in_proj_qkv", "in_proj_z", "in_proj_b", "in_proj_a", "out_proj")
MLP = ("gate_proj", "up_proj", "down_proj")


def log(msg: str) -> None:
    print(f"[look-train {time.strftime('%H:%M:%S', time.gmtime())}] {msg}", flush=True)


# ------------------------------------------------------------------------------------------------ inputs (pure)
def parse_hyperparameters(raw: dict) -> dict:
    """SageMaker hyperparameters (strings, often JSON-encoded) -> typed values."""
    out = {}
    for k, v in (raw or {}).items():
        if isinstance(v, str):
            try:
                v = json.loads(v)
            except ValueError:
                pass
            if isinstance(v, str) and k == "config":     # a doubly encoded JSON object
                v = json.loads(v)
        out[k] = v
    for k in ("deadline_s", "min_p", "seed"):
        if k in out and out[k] is not None:
            out[k] = float(out[k]) if k == "min_p" else int(float(out[k]))
    if out.get("mode", "train") not in ("train", "eval"):
        raise ValueError(f"mode {out.get('mode')!r}: want train or eval")
    if not isinstance(out.get("config"), dict):
        raise ValueError("hyperparameter config: want the candidate's vlm/config.json object")
    return out


def _bad_member(m: tarfile.TarInfo, dest: Path) -> str | None:
    name = m.name
    if not (m.isfile() or m.isdir()):
        return f"{name}: not a regular file or dir (links and devices are refused)"
    if name.startswith("/") or "\\" in name or any(p == ".." for p in name.split("/")):
        return f"{name}: absolute or escaping path"
    target = (dest / name).resolve()
    if target != dest.resolve() and dest.resolve() not in target.parents:
        return f"{name}: outside the destination"
    return None


def safe_extract(tar_path, dest) -> list[str]:
    """Extract a tarball into dest; any link, device, absolute path or `..` refuses the whole archive (ValueError)."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tar_path, "r:*") as tf:
        members = tf.getmembers()
        for m in members:
            why = _bad_member(m, dest)
            if why:
                raise ValueError(f"{tar_path}: {why}")
        for m in members:
            p = dest / m.name
            if m.isdir():
                p.mkdir(parents=True, exist_ok=True)
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            with tf.extractfile(m) as src, open(p, "wb") as f:
                while True:
                    b = src.read(1 << 22)
                    if not b:
                        break
                    f.write(b)
    return [m.name for m in members]


def find_dir(root, marker: str) -> Path:
    """The dir under root (root itself, or at most two levels down) that holds `marker`; exactly one."""
    root = Path(root)
    if (root / marker).exists():
        return root
    hits = sorted({p.parent for p in root.glob(f"*/{marker}")} | {p.parent for p in root.glob(f"*/*/{marker}")})
    if len(hits) != 1:
        raise FileNotFoundError(f"{root}: want exactly one dir with {marker}, found {[str(h) for h in hits]}")
    return hits[0]


def channel(ch: Path, marker: str, work: Path) -> Path:
    """A channel dir -> the dir holding `marker`: as is, or after extracting its tarballs into work/<channel>."""
    try:
        return find_dir(ch, marker)
    except FileNotFoundError:
        pass
    tars = sorted(p for p in ch.iterdir() if p.is_file() and tarfile.is_tarfile(p))   # the stored adapter has no suffix
    if not tars:
        raise FileNotFoundError(f"{ch}: no {marker} and no tarball")
    dst = work / ch.name
    for t in tars:
        safe_extract(t, dst)
    return find_dir(dst, marker)


def soft_target(row: dict) -> list[float]:
    """The row's target over its question's choices (choice order), normalised to sum 1."""
    ch = K.QUESTIONS[row["q"]]["choices"]
    if list(row.get("choices") or ch) != ch:
        raise ValueError(f"row {row.get('id')}: choices {row.get('choices')} != the enum's {ch}")
    t = [max(0.0, float((row.get("target") or {}).get(c, 0.0))) for c in ch]
    s = sum(t)
    if s <= 0:
        raise ValueError(f"row {row.get('id')}: empty target")
    return [v / s for v in t]


def load_rows(path: Path, cfg: dict, limit: int | None = None, per_q: int | None = None) -> list[dict]:
    """The dataset's rows this config trains/evaluates: its questions, its sources (weight x the source weight; a zero
    weight drops the row), its cameras (the row's cams in that set, top required)."""
    qs = set(K.questions_of(cfg))
    sw = cfg["data"]["sources"]
    cams = cfg["model"]["cams"]
    out = []
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if r["q"] not in qs or float(sw.get(r.get("source"), 0.0)) <= 0:
            continue
        cs = [c for c in K.CAMS if c in cams and c in (r.get("images") or {})]
        if "top" not in cs:
            continue
        r["_cams"] = cs
        r["_w"] = float(r.get("weight", 1.0)) * float(sw[r["source"]])
        r["_t"] = soft_target(r)
        out.append(r)
    if per_q:                           # at most per_q rows of each question (box runs only), deterministic
        by: dict = {}
        for i, r in enumerate(out):
            by.setdefault(r["q"], []).append(i)
        keep = set()
        for q, idx in sorted(by.items()):
            keep |= set(idx if len(idx) <= per_q else random.Random(SEED).sample(idx, per_q))
        out = [r for i, r in enumerate(out) if i in keep]
    if limit and len(out) > limit:      # a deterministic random subset (box runs only), in file order
        keep = set(random.Random(SEED).sample(range(len(out)), limit))
        out = [r for i, r in enumerate(out) if i in keep]
    return out


def batches(n: int, size: int, seed: int, epoch: int) -> list[list[int]]:
    idx = list(range(n))
    random.Random(seed * 1000003 + epoch).shuffle(idx)
    return [idx[i:i + size] for i in range(0, n, size)]


def lr_at(step: int, total: int, lr: float, warmup: float = WARMUP) -> float:
    w = max(1, int(round(total * warmup)))
    if step < w:
        return lr * (step + 1) / w
    return lr * 0.5 * (1 + math.cos(math.pi * min(1.0, (step - w) / max(1, total - w))))


def target_regex(targets: str) -> str:
    names = ATTN + (MLP if targets == "attn_mlp" else ())
    return r".*language_model\.layers\.\d+\.(self_attn|linear_attn|mlp)\.(" + "|".join(names) + r")$"


def sha256_file(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def adapter_sums(d: Path) -> dict:
    """{file name: sha256} of the adapter dir's files (adapter.sha256 is these as sha256sum lines, `adapter/<name>`)."""
    return {p.name: sha256_file(p) for p in sorted(Path(d).iterdir()) if p.is_file()}


def write_adapter_sums(out: Path) -> dict:
    """out/adapter.sha256 from out/adapter/ -> the sums (vlm/sm/finalize.py verify_adapter reads it)."""
    sums = adapter_sums(Path(out) / "adapter")
    (Path(out) / "adapter.sha256").write_text("".join(f"{h}  adapter/{n}\n" for n, h in sorted(sums.items())))
    return sums


def pct(xs, q: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return s[min(len(s) - 1, int(math.ceil(q * len(s))) - 1)]


# ------------------------------------------------------------------------------------------------ torch parts
class Frames:
    """Dataset images, decoded once (they are small)."""

    def __init__(self, root: Path, px: int):
        self.root, self.px, self.cache = root, px, {}

    def get(self, rel: str):
        from floor import vlmnet as N
        if rel not in self.cache:
            self.cache[rel] = N.prep((self.root / rel).read_bytes(), self.px)
        return self.cache[rel]

    def of(self, row: dict) -> list:
        return [self.get(row["images"][c]) for c in row["_cams"]]


def forward_letters(model, proc, rows, frames: Frames, ids, device, px: int):
    from floor import vlmnet as N
    items = [(r["q"], r.get("ctx") or {}, r["_cams"], frames.of(r)) for r in rows]
    batch = N.encode(proc, items, px).to(device)
    return N.letter_logits(model, batch, ids)


def row_loss(logits, rows):
    """Soft-target CE over each row's choice letters, times its weight; mean over the rows."""
    import torch
    L = logits.shape[1]
    tgt = torch.zeros(len(rows), L, device=logits.device)
    mask = torch.full((len(rows), L), float("-inf"), device=logits.device)
    w = torch.tensor([r["_w"] for r in rows], device=logits.device)
    for i, r in enumerate(rows):
        n = len(r["_t"])
        tgt[i, :n] = torch.tensor(r["_t"], device=logits.device)
        mask[i, :n] = 0.0
    lp = torch.log_softmax(logits + mask, dim=-1).masked_fill(mask == float("-inf"), 0.0)
    ce = -(tgt * lp).sum(-1)
    return (ce * w).mean(), ce.detach()


def build(base: Path, cfg: dict, device: str, adapter: Path | None, train: bool):
    import torch
    from floor import vlmnet as N
    model = N.load_model(base, device)
    for p in model.parameters():
        p.requires_grad_(False)
    from peft import LoraConfig, PeftModel, get_peft_model
    m = cfg["model"]
    if adapter is not None:
        model = PeftModel.from_pretrained(model, str(adapter), is_trainable=train)
    else:
        lc = LoraConfig(r=m["lora_r"], lora_alpha=m["lora_alpha"], lora_dropout=m["lora_dropout"],
                        target_modules=target_regex(m["targets"]), bias="none",
                        modules_to_save=["merger"] if m["tune_connector"] else None)
        model = get_peft_model(model, lc)
    model.to(device)
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    total = sum(p.numel() for p in model.parameters())
    torch.cuda.empty_cache() if device.startswith("cuda") else None
    return model, N.load_processor(base), {"trainable": trainable, "total": total}


def train_loop(model, proc, rows, frames, cfg, device, deadline_at: float, seed: int, px: int) -> dict:
    import torch
    from floor import vlmnet as N
    m = cfg["model"]
    ids = N.letter_ids(proc.tokenizer)
    bs = int(m["batch"])
    micro = max(1, min(MICRO, bs))
    per_epoch = math.ceil(len(rows) / bs)
    total = per_epoch * int(m["epochs"])
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=m["lr"], weight_decay=0.0, betas=(0.9, 0.999))
    model.train()
    curve, step, seen, t0, hit = [], 0, 0, time.time(), False
    for ep in range(int(m["epochs"])):
        for b in batches(len(rows), bs, seed, ep):
            if time.time() >= deadline_at:
                hit = True
                break
            for g in opt.param_groups:
                g["lr"] = lr_at(step, total, m["lr"])
            opt.zero_grad(set_to_none=True)
            tot = 0.0
            for i in range(0, len(b), micro):
                chunk = [rows[j] for j in b[i:i + micro]]
                with torch.autocast("cuda", dtype=torch.bfloat16, enabled=device.startswith("cuda")):
                    lg = forward_letters(model, proc, chunk, frames, ids, device, px)
                loss, _ = row_loss(lg, chunk)
                (loss * len(chunk) / len(b)).backward()
                tot += float(loss) * len(chunk) / len(b)
            torch.nn.utils.clip_grad_norm_(params, 1.0)
            opt.step()
            step += 1
            seen += len(b)
            if step == 1 or step % 5 == 0 or step == total:
                curve.append([step, round(tot, 5)])
                log(f"step {step}/{total} epoch {ep} loss {tot:.4f} ({seen / max(1e-9, time.time() - t0):.1f} ex/s)")
        if hit:
            break
    wall = time.time() - t0
    model.eval()
    return {"loss": curve, "steps": step, "steps_planned": total, "epochs": int(m["epochs"]), "examples_seen": seen,
            "train_rows": len(rows), "examples_per_s": round(seen / max(1e-9, wall), 3), "train_s": round(wall, 1),
            "deadline_hit": hit, "micro_batch": micro}


def score(model, proc, rows, frames, device, px: int, tuned: bool) -> list[list[float]]:
    """Choice probabilities of every row, tuned or with the adapter disabled (the base)."""
    import torch
    from floor import vlmnet as N
    ids = N.letter_ids(proc.tokenizer)
    out = []
    with torch.inference_mode():
        for i in range(0, len(rows), MICRO):
            chunk = rows[i:i + MICRO]
            if tuned:
                lg = forward_letters(model, proc, chunk, frames, ids, device, px)
            else:
                with model.disable_adapter():
                    lg = forward_letters(model, proc, chunk, frames, ids, device, px)
            for r, l in zip(chunk, lg.cpu().tolist()):
                out.append(N.softmax(l[:len(r["_t"])]))
    return out


def eval_tables(rows, probs, min_p: float) -> dict:
    """{"questions": {q: table}, "by_condition": {q: {cond: {n, agreement}}}, "gt": {q: table}}, plus "by_scene":
    {q: {room: table}} when any held-back row comes from the multi-scene set (meta.scene; lineage cells = P4a)."""
    per, cond, gt, scene = {}, {}, {}, {}
    for r, p in zip(rows, probs):
        ch = K.QUESTIONS[r["q"]]["choices"]
        i = max(range(len(ch)), key=lambda j: p[j])
        ti = max(range(len(ch)), key=lambda j: r["_t"][j])
        rec = {"truth": ch[ti], "pred": ch[i], "conf": p[i], "score": p[0]}
        per.setdefault(r["q"], []).append(rec)
        c = (r.get("meta") or {}).get("condition") or "?"
        cond.setdefault(r["q"], {}).setdefault(c, []).append(rec)
        if r.get("source") == "gt":
            gt.setdefault(r["q"], []).append(rec)
        if r.get("source") in ("gt", "multiscene"):
            m = r.get("meta") or {}
            room = m.get("scene") if r.get("source") == "multiscene" else "P4a (lineage cells)"
            if r.get("source") == "multiscene" and m.get("task") == "P4a":
                room = "P4a (dressed, multi-scene)"
            scene.setdefault(r["q"], {}).setdefault(room or "?", []).append(rec)

    def tab(q, recs):
        ch = K.QUESTIONS[q]["choices"]
        return M.table(recs, min_p, positive=ch[0] if len(ch) == 2 else None)
    out = {"questions": {q: tab(q, v) for q, v in sorted(per.items())},
           "by_condition": {q: {c: {"n": len(v), "agreement": M.accuracy([x["truth"] for x in v], [x["pred"] for x in v])}
                                for c, v in sorted(d.items())} for q, d in sorted(cond.items())},
           "gt": {q: tab(q, v) for q, v in sorted(gt.items())}}
    if any(r.get("source") == "multiscene" for r in rows):
        out["by_scene"] = {q: {s: tab(q, v) for s, v in sorted(d.items())} for q, d in sorted(scene.items())}
    return out


def latency(model, proc, rows, dataset: Path, meta: dict, device: str, px: int) -> dict:
    """Single-example inference on this GPU (warm, synchronised): one question, all cams and top only."""
    from floor import vlmnet as N
    if not rows:
        return {}
    look = N.Look(model, proc, meta, device, None, px)
    out = {}
    for name, cams in (("cams_all", None), ("cams_top", ["top"])):
        ms = []
        for k in range(LAT_WARM + LAT_CALLS):
            r = rows[k % len(rows)]
            frames = {c: (dataset / r["images"][c]).read_bytes() for c in r["_cams"]}
            res = look.ask(r["q"], frames, r.get("ctx"), cams=cams or r["_cams"])
            if k >= LAT_WARM:
                ms.append(res["ms"])
        out[name] = {"n": len(ms), "p50_ms": pct(ms, 0.5), "p95_ms": pct(ms, 0.95)}
    return out


def run(base: Path, dataset: Path, out: Path, cfg: dict, mode: str, deadline_s: int, min_p: float, seed: int,
        adapter: Path | None = None, base_sha256: str = "", dataset_sha256: str = "", limit: int | None = None,
        per_q: int | None = None, hold_per_q: int | None = None) -> dict:
    import torch
    from floor import vlmnet as N
    t_start = time.time()
    deadline_at = t_start + max(0, int(deadline_s))
    cfg = K.check_config(cfg, {})
    random.seed(seed)
    torch.manual_seed(seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    px = int(cfg["model"]["image_px"])
    out.mkdir(parents=True, exist_ok=True)
    train_rows = load_rows(dataset / "train.jsonl", cfg, limit, per_q) if mode == "train" else []
    hold = load_rows(dataset / "holdback.jsonl", cfg, limit, hold_per_q)
    log(f"mode {mode}: {len(train_rows)} train rows, {len(hold)} held-back rows, device {device}, px {px}")
    if mode == "train" and not train_rows:
        raise SystemExit("no training rows for this config")
    frames = Frames(dataset, px)
    model, proc, counts = build(base, cfg, device, adapter, train=(mode == "train"))
    log(f"model: {counts['trainable']:,} trainable of {counts['total']:,} params")
    if device.startswith("cuda"):
        torch.cuda.reset_peak_memory_stats()
    metrics = {"format": "jh-vlm-metrics/1", "mode": mode, "seed": seed, "config_sha256": K.config_sha(cfg, base_sha256),
               "base_sha256": base_sha256, "dataset_sha256": dataset_sha256, "params": counts, "px": px,
               "versions": N.env_info(), "deadline_s": deadline_s}
    if mode == "train":
        metrics.update(train_loop(model, proc, train_rows, frames, cfg, device, deadline_at, seed, px))
        ad = out / "adapter"
        model.save_pretrained(str(ad))
        (ad / "README.md").unlink(missing_ok=True)   # peft's card names local paths: not part of the artifact
        meta = {"format": N.ADAPTER_FORMAT, "questions": sorted({r["q"] for r in train_rows}), "base_sha256": base_sha256,
                "config_sha256": metrics["config_sha256"], "cams": cfg["model"]["cams"], "px": px}
        (ad / N.META_FILE).write_text(json.dumps(meta, indent=1, sort_keys=True) + "\n")
        metrics["adapter_files"] = write_adapter_sums(out)
        metrics["adapter_dir_sha256"] = N.adapter_sha256(ad)
    else:
        mp = Path(adapter) / N.META_FILE
        meta = json.loads(mp.read_text()) if mp.exists() else {"questions": K.questions_of(cfg), "cams": cfg["model"]["cams"]}
        metrics["adapter_files"] = adapter_sums(Path(adapter))
        metrics["adapter_dir_sha256"] = N.adapter_sha256(adapter)
    if device.startswith("cuda"):
        metrics["peak_mem_gb"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
    # ---- evaluate: tuned vs the untuned base on the held-back rows
    t_eval = time.time()
    ev = {"format": "jh-vlm-eval/1", "min_p": min_p, "n": len(hold), "adapter_files": metrics["adapter_files"]}
    if hold:
        pt = score(model, proc, hold, frames, device, px, tuned=True)
        pb = score(model, proc, hold, frames, device, px, tuned=False)
        ev["tuned"], ev["base"] = eval_tables(hold, pt, min_p), eval_tables(hold, pb, min_p)
        ev["enabled"] = M.enabled(ev["tuned"]["questions"], ev["base"]["questions"])
        ev["latency"] = latency(model, proc, hold, dataset, meta, device, px)
    else:
        ev["enabled"] = []
    ev["eval_s"] = round(time.time() - t_eval, 1)
    metrics["wall_s"] = round(time.time() - t_start, 1)
    (out / "metrics.json").write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")
    (out / "evaluate.json").write_text(json.dumps(ev, indent=1, sort_keys=True) + "\n")
    log(f"done: enabled {ev['enabled']}; wall {metrics['wall_s']} s")
    return {"metrics": metrics, "evaluate": ev}


def config_min_p(cfg: dict) -> float:
    """The config's settle threshold (block `settle`; `judge` in drafts before Nov 18 22:00Z)."""
    c = K.check_config(cfg, {})
    return float((c.get("settle") or c.get("judge") or {}).get("min_p", 0.85))


def work_dir(candidates) -> Path:
    """The first candidate dir that can be created and written (extracted channels go there)."""
    for d in candidates:
        try:
            Path(d).mkdir(parents=True, exist_ok=True)
            probe = Path(d) / ".w"
            probe.write_text("x")
            probe.unlink()
            return Path(d)
        except OSError:
            continue
    raise SystemExit(f"no writable work dir among {[str(c) for c in candidates]}")


def sm_main() -> int:
    hp = parse_hyperparameters(json.loads(HP_FILE.read_text()))
    data = SM / "input/data"
    work = work_dir([data / "_work", Path("/tmp/jh-vlm-work")])
    base = channel(data / "base", "config.json", work)
    dataset = channel(data / "dataset", "train.jsonl", work) if hp.get("mode", "train") == "train" \
        else channel(data / "dataset", "holdback.jsonl", work)
    adapter = channel(data / "adapter", "adapter_config.json", work) if (data / "adapter").is_dir() else None
    if hp.get("mode") == "eval" and adapter is None:
        raise SystemExit("mode eval needs the adapter channel")
    run(base, dataset, SM / "model", hp["config"], hp.get("mode", "train"), int(hp.get("deadline_s", 1800)),
        float(hp.get("min_p", config_min_p(hp["config"]))), int(hp.get("seed", SEED)),
        adapter, str(hp.get("base_sha256", "")), str(hp.get("dataset_sha256", "")))
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--base" not in argv and HP_FILE.exists():
        return sm_main()
    ap = argparse.ArgumentParser(prog="vlm/train/entry.py")
    ap.add_argument("--base", required=True)
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--config", required=True, help="a vlm/config.json file")
    ap.add_argument("--mode", default="train", choices=("train", "eval"))
    ap.add_argument("--deadline-s", type=int, default=1800)
    ap.add_argument("--adapter")
    ap.add_argument("--min-p", type=float)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--per-q", type=int, help="at most this many training rows per question")
    ap.add_argument("--hold-per-q", type=int, help="at most this many held-back rows per question")
    ap.add_argument("--base-sha256", default="")
    ap.add_argument("--dataset-sha256", default="")
    a = ap.parse_args(argv)
    from floor import vlmnet as N
    cfg = json.loads(Path(a.config).read_text())
    base = N.snapshot_dir(a.base)
    min_p = a.min_p if a.min_p is not None else config_min_p(cfg)
    run(base, Path(a.dataset), Path(a.out), cfg, a.mode, a.deadline_s, min_p, a.seed,
        Path(a.adapter) if a.adapter else None, a.base_sha256, a.dataset_sha256, a.limit, a.per_q, a.hold_per_q)
    return 0


if __name__ == "__main__":
    sys.exit(main())
