"""The hand skill's frozen encoder asset (D59, docs/concepts/vla-skill.md): ONE file, `encoder.pt`, built once and
pinned by sha256 in the exam key (`vla.encoder.sha256`). It holds

- `vit_state`: a small student ViT (4 layers, width 192, 8 px patches, 96 px images -> a 12 x 12 token grid; the
  floor/vlanet.py ViT class) distilled from SigLIP-B/16 (`google/siglip-base-patch16-224`, pinned revision) patch
  features at 192 px (12 x 12 grid; cosine + MSE through a linear head, as in microVLA's distill phase, MIT) on TRAIN
  frames only: the archive shards (vla/archive.json train episodes, never `holdback`) and lineage-3 train cells'
  `crystal_frames/*.jpg` (every cell checked with night.trainset.cell_problem against the lineage-3 exam and its
  spec's split/phase = train/day|rehearse);
- `words` + `word_vecs`: the word table: the SigLIP text tower's pooled embedding (768-d, L2-normalised, fp16) of each
  word of a generic English vocabulary (the SigLIP tokenizer's whole-word pieces, lowercased), plus every word of the
  archive instructions, P4a's work order and the sub-goal prefixes (vla/key.py GOAL_TEXT). Never built from task
  packages (tasks/T*) or anything first-time / held-out;
- `vit`, `recipe`: the shapes and how it was made (teacher, revision, frames by source, steps, losses).

Steps (each bounded; heavy work only on the GPU box):

    python3 -m vla.encoder frames --out DIR                       # devbox: the checked lineage-3 train frames list
    python3 -m vla.encoder build --siglip SNAPSHOT --episodes D --jpgs D --out encoder.pt   # box (torch, transformers)
    python3 -m vla.encoder publish encoder.pt --recipe recipe.json  # devbox: /data/jane-hegemon/models/vla-encoder/<sha256>

`fake(path, words)` writes a small random asset of the same format (tests, the runtime's fakes).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time
from pathlib import Path

NAME = "siglip-b16-distill-v1"
TEACHER = "google/siglip-base-patch16-224"
REVISION = "7fd15f0689c79d79e38b1c2e2e2370a7bf2761ed"   # the snapshot downloaded on jh-jh-vla-1, Nov 18 2026
VIT = {"px": 96, "patch": 8, "width": 192, "depth": 4, "heads": 3}
TEACHER_PX = 192          # SigLIP at 192 px: 16 px patches -> the same 12 x 12 grid as the student
TEXT_DIM = 768
ASSET_ROOT = Path(os.environ.get("JH_VLA_ENCODER_ROOT", "/data/jane-hegemon/models/vla-encoder"))
L3_SHARED = Path("/data/jane-hegemon/runs/lineage-3/shared")
REPO = Path(__file__).resolve().parents[1]
P4A_TEXT = "move the white ceramic ball (densetone) from its sample dish into the alumina boat"   # floor/realtime TASK_TEXT


# ------------------------------------------------------------------------------------------------ devbox: frames
def l3_train_frames(shared: Path = L3_SHARED, exam_path: Path | None = None) -> tuple[list[str], dict]:
    """Every crystal frame of a lineage-3 TRAIN cell (relative to `shared`), and a report. A cell counts only if its
    spec's (scenario, cell_seed) passes night.trainset.cell_problem for the lineage-3 exam and its spec says split
    train, phase day or rehearse; anything else is skipped (and counted)."""
    sys.path.insert(0, str(REPO))
    from night import trainset as TS  # noqa: PLC0415
    exam = json.loads(Path(exam_path or REPO / "pack/exams/lineage-3.json").read_text())
    out, rep = [], {"cells": 0, "skipped": {}, "frames": 0}
    for spec in sorted(Path(shared).glob("*/*/spec.json")):
        d = spec.parent
        top = d.parent.name
        if not (top.startswith("day-") or top.startswith("rehearse-")):
            rep["skipped"]["not a day or rehearsal dir"] = rep["skipped"].get("not a day or rehearsal dir", 0) + 1
            continue
        try:
            s = json.loads(spec.read_text())
        except (OSError, ValueError):
            rep["skipped"]["unreadable spec"] = rep["skipped"].get("unreadable spec", 0) + 1
            continue
        fl, jh = s.get("floor") or {}, s.get("jh") or {}
        why = TS.cell_problem({"scenario": fl.get("scenario"), "seed": fl.get("cell_seed")}, exam)
        if why is None and (jh.get("split") != "train" or fl.get("split") != "train"):
            why = "spec split is not train"
        if why is None and jh.get("phase") not in ("day", "rehearse"):
            why = "phase is not day or rehearse"
        if why is not None:
            k = why.split(": ", 1)[-1]
            rep["skipped"][k] = rep["skipped"].get(k, 0) + 1
            continue
        rep["cells"] += 1
        for f in sorted((d / "crystal_frames").glob("*.jpg")):
            out.append(str(f.relative_to(shared)))
    rep["frames"] = len(out)
    return out, rep


# ------------------------------------------------------------------------------------------------ the word table
def vocabulary(tokenizer_vocab, texts) -> list[str]:
    """Generic vocabulary (the tokenizer's whole-word pieces, ASCII letters, lowercased) + every word of `texts`."""
    sys.path.insert(0, str(REPO))
    from floor.vlanet import words as split_words  # noqa: PLC0415
    vocab = set()
    for p in tokenizer_vocab:
        if p.startswith("\u2581") and p[1:].isascii() and p[1:].isalpha():
            vocab.add(p[1:].lower())
    for t in texts:
        vocab.update(split_words(t))
    vocab.update(str(i) for i in range(101))
    return sorted(vocab)


def instruction_texts(archive_json: Path | None = None) -> list[str]:
    """The instructions the table must cover: the archive's (vla/archive.json, train + holdback: the same 6 prompts),
    P4a's work order and the sub-goal prefixes."""
    sys.path.insert(0, str(REPO))
    from vla import key as VK  # noqa: PLC0415
    texts = [P4A_TEXT, *[t for t in VK.GOAL_TEXT.values() if t]]
    p = Path(archive_json or REPO / "vla/archive.json")
    if p.exists():
        texts += sorted({e["instruction"] for e in json.loads(p.read_text()).get("episodes", []) if e.get("instruction")})
    return texts


# ------------------------------------------------------------------------------------------------ fake (tests)
def fake(path, words_list=None, seed: int = 0, text_dim: int = TEXT_DIM) -> str:
    """A random-init asset of the real format (tests; never published). Returns its sha256."""
    import torch  # noqa: PLC0415
    sys.path.insert(0, str(REPO))
    from floor import vlanet as N  # noqa: PLC0415
    g = torch.Generator().manual_seed(seed)
    torch.manual_seed(seed)
    vit = N.classes()["ViT"](VIT["px"], VIT["patch"], VIT["width"], VIT["depth"], VIT["heads"])
    words_list = sorted(set(words_list or ["pick", "up", "the", "white", "ball", "place", "push", "into", "boat"]))
    vecs = torch.randn(len(words_list), text_dim, generator=g)
    vecs = (vecs / vecs.norm(dim=1, keepdim=True)).half()
    obj = {"format": N.ENCODER_FORMAT, "name": "fake", "vit": dict(VIT), "text_dim": text_dim,
           "vit_state": {k: v.detach().clone() for k, v in vit.state_dict().items()},
           "words": words_list, "word_vecs": vecs, "recipe": {"fake": True, "seed": seed}}
    torch.save(obj, str(path))
    return N.sha256_file(path)


# ------------------------------------------------------------------------------------------------ box: build
def _frames_from_episodes(paths: list[str], per_ep: int, px: int, seed: int) -> tuple:
    """Up to `per_ep` observations per episode (evenly spaced), every camera -> uint8 [N, px, px, 3], counts."""
    import numpy as np  # noqa: PLC0415
    from floor import vlaio  # noqa: PLC0415
    out, n_ep, skipped = [], 0, 0
    for p in paths:
        ep = vlaio.read_episode(p)
        if ep["meta"].get("holdback") or ep["meta"].get("split") != "train":
            skipped += 1
            continue
        n = len(ep["obs_idx"])
        idx = np.unique(np.linspace(0, n - 1, min(per_ep, n)).round().astype(int)) if n else []
        for cam in ep["cams"]:
            for i in idx:
                out.append(vlaio.resize(vlaio.decode(ep, cam, int(i)), px))
        n_ep += 1
    return out, n_ep, skipped


def _ep_worker(args):
    return _frames_from_episodes(*args)


def build(siglip: str, episodes: list[str], jpgs: list[str], out: str, steps: int = 3000, batch: int = 128,
          per_ep: int = 24, texts: list[str] | None = None, workers: int = 8, seed: int = 0, log=print) -> dict:
    """Distil the student ViT + embed the word table; write `out` (encoder.pt). Returns the recipe."""
    import numpy as np  # noqa: PLC0415
    import torch  # noqa: PLC0415
    import torch.nn.functional as F  # noqa: PLC0415
    from multiprocessing import Pool  # noqa: PLC0415
    from PIL import Image  # noqa: PLC0415
    from transformers import AutoTokenizer, SiglipTextModel, SiglipVisionModel  # noqa: PLC0415
    from floor import vlanet as N  # noqa: PLC0415
    t0 = time.time()
    torch.manual_seed(seed)
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    px = VIT["px"]
    # ---- frames
    chunks = [(episodes[i::workers], per_ep, px, seed) for i in range(workers)] if episodes else []
    frames, n_ep, ep_skipped = [], 0, 0
    if chunks:
        with Pool(workers) as pool:
            for fr, ne, sk in pool.imap_unordered(_ep_worker, chunks):
                frames += fr
                n_ep += ne
                ep_skipped += sk
    n_archive = len(frames)
    for j in jpgs:
        frames.append(np.asarray(Image.open(j).convert("RGB").resize((px, px), Image.BILINEAR)))
    n_l3 = len(frames) - n_archive
    if len(frames) < 64:
        raise SystemExit(f"too few frames ({len(frames)})")
    allf = torch.from_numpy(np.stack(frames)).permute(0, 3, 1, 2).contiguous()   # [N, 3, px, px] uint8
    del frames
    rng = np.random.default_rng(seed)
    perm = rng.permutation(len(allf))
    nval = max(64, len(allf) // 50)
    val, train = allf[perm[:nval]].to(dev), allf[perm[nval:]].to(dev)
    log(json.dumps({"frames": int(len(allf)), "archive": n_archive, "archive_episodes": n_ep,
                    "episodes_skipped": ep_skipped, "lineage3": n_l3, "val": nval, "s": round(time.time() - t0, 1)}))
    # ---- teacher + student
    dt = torch.bfloat16 if dev.type == "cuda" else torch.float32
    teacher = SiglipVisionModel.from_pretrained(siglip, torch_dtype=dt, local_files_only=True).to(dev).eval()
    teacher.requires_grad_(False)
    student = N.classes()["ViT"](px, VIT["patch"], VIT["width"], VIT["depth"], VIT["heads"]).to(dev)
    head = torch.nn.Linear(VIT["width"], teacher.config.hidden_size).to(dev)
    params = [*student.parameters(), *head.parameters()]
    opt = torch.optim.AdamW(params, lr=1e-3, weight_decay=0.01)
    ac = (lambda: torch.autocast("cuda", dtype=torch.bfloat16)) if dev.type == "cuda" else __import__("contextlib").nullcontext

    def target(x):
        with torch.no_grad(), ac():
            y = F.interpolate(x.float().div(127.5).sub(1), size=TEACHER_PX, mode="bilinear", align_corners=False)
            t = teacher(pixel_values=y.to(dt), interpolate_pos_encoding=True).last_hidden_state.float()
            return F.layer_norm(t, t.shape[-1:])

    def dloss(x):
        with ac():
            pred = head(student(x)).float()
        t = target(x)
        return (1 - F.cosine_similarity(pred, t, dim=-1)).mean() + F.mse_loss(pred, t)

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from vla.train import augment, color_jitter  # noqa: PLC0415
    losses = []
    for step in range(1, steps + 1):
        student.train()
        x = train[torch.randint(len(train), (batch,), device=dev)]
        x = color_jitter(augment(x[:, None]))[:, 0]
        loss = dloss(x)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        lr = 1e-3 * min(step / 100, 1) * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * step / steps)))
        for g in opt.param_groups:
            g["lr"] = lr
        opt.step()
        if step % 100 == 0 or step == steps:
            losses.append([step, round(loss.item(), 5)])
            log(json.dumps({"distill_step": step, "loss": losses[-1][1], "s": round(time.time() - t0, 1)}))
    student.eval()
    with torch.no_grad():
        vl = [dloss(val[i:i + 256]).item() for i in range(0, len(val), 256)]
    val_loss = float(np.mean(vl))
    log(json.dumps({"distill_val_loss": round(val_loss, 5)}))
    del teacher
    # ---- the word table
    tok = AutoTokenizer.from_pretrained(siglip, local_files_only=True)
    text = SiglipTextModel.from_pretrained(siglip, torch_dtype=torch.float32, local_files_only=True).to(dev).eval()
    texts = list(texts or [])
    vocab = vocabulary(tok.get_vocab(), texts)
    vecs = []
    with torch.no_grad():
        for i in range(0, len(vocab), 512):
            enc = tok(vocab[i:i + 512], padding="max_length", max_length=64, truncation=True, return_tensors="pt")
            pooled = text(input_ids=enc["input_ids"].to(dev)).pooler_output.float()
            vecs.append(F.normalize(pooled, dim=-1).half().cpu())
    vecs = torch.cat(vecs)
    covered = {t: [w for w in N.words(t) if w not in set(vocab)] for t in texts}
    recipe = {"teacher": TEACHER, "revision": REVISION, "teacher_px": TEACHER_PX, "student": dict(VIT),
              "distill": {"steps": steps, "batch": batch, "lr": 1e-3, "loss": "1 - cos + mse vs layer-normed SigLIP "
                          "last_hidden_state (12 x 12 at 192 px)", "augment": "shift 4 px + brightness/contrast 0.1",
                          "final_train_loss": losses[-1][1] if losses else None, "val_loss": round(val_loss, 5),
                          "curve": losses},
              "frames": {"total": int(len(allf)), "archive": n_archive, "archive_episodes": n_ep,
                         "archive_per_episode_obs": per_ep, "lineage3_crystal": n_l3, "val": nval},
              "words": {"count": len(vocab), "source": "SigLIP tokenizer whole-word pieces (lowercased) + archive "
                        "instructions + P4a work order + sub-goal prefixes + 0..100", "pooled": "SiglipTextModel "
                        "pooler_output, padding max_length 64, L2-normalised, fp16", "missing": covered},
              "built_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "wall_s": round(time.time() - t0, 1),
              "device": torch.cuda.get_device_name(0) if dev.type == "cuda" else "cpu"}
    obj = {"format": N.ENCODER_FORMAT, "name": NAME, "vit": dict(VIT), "text_dim": TEXT_DIM,
           "vit_state": {k: v.detach().float().cpu().clone() for k, v in student.state_dict().items()},
           "words": vocab, "word_vecs": vecs, "recipe": recipe}
    tmp = out + ".tmp"
    torch.save(obj, tmp)
    os.replace(tmp, out)
    recipe["sha256"] = N.sha256_file(out)
    recipe["bytes"] = os.path.getsize(out)
    return recipe


# ------------------------------------------------------------------------------------------------ devbox: publish
def publish(path: str, recipe: dict, root: Path = ASSET_ROOT) -> Path:
    """Copy the asset to root/<sha256> (the file itself, read-only: vla/job.py encoder_path) with its recipe beside it
    (root/<sha256>.recipe.json) and append a row to root/index.jsonl."""
    import shutil  # noqa: PLC0415
    h = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    dst = root / h
    if not dst.exists():
        tmp = root / f".{h}.tmp"
        shutil.copyfile(path, tmp)
        if hashlib.sha256(tmp.read_bytes()).hexdigest() != h:
            tmp.unlink()
            raise SystemExit("copy changed the bytes")
        os.chmod(tmp, 0o444)
        os.replace(tmp, dst)
        rp = root / f"{h}.recipe.json"
        rp.write_text(json.dumps(recipe, indent=1, sort_keys=True) + "\n")
        os.chmod(rp, 0o444)
        row = {"sha256": h, "name": NAME, "path": str(dst), "bytes": dst.stat().st_size, "teacher": TEACHER,
               "revision": REVISION, "words": (recipe.get("words") or {}).get("count"),
               "frames": recipe.get("frames"), "distill_val_loss": (recipe.get("distill") or {}).get("val_loss"),
               "built_utc": recipe.get("built_utc")}
        with open(root / "index.jsonl", "a") as f:
            f.write(json.dumps(row, sort_keys=True) + "\n")
    return dst


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="vla.encoder")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("frames")
    a.add_argument("--out", required=True, help="writes files.txt (relative to the shared dir) + report.json")
    a.add_argument("--shared", default=str(L3_SHARED))
    b = sub.add_parser("build")
    b.add_argument("--siglip", required=True, help="the local SigLIP snapshot dir (pinned revision)")
    b.add_argument("--episodes", default="", help="a dir of jh-vla-episode/1 .npz (recursive); holdback skipped")
    b.add_argument("--jpgs", default="", help="a dir of checked lineage-3 crystal frames (recursive)")
    b.add_argument("--archive-json", default="")
    b.add_argument("--out", required=True)
    b.add_argument("--steps", type=int, default=3000)
    b.add_argument("--batch", type=int, default=128)
    b.add_argument("--per-ep", type=int, default=24)
    b.add_argument("--workers", type=int, default=8)
    p = sub.add_parser("publish")
    p.add_argument("path")
    p.add_argument("--recipe", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "frames":
        files, rep = l3_train_frames(Path(args.shared))
        o = Path(args.out)
        o.mkdir(parents=True, exist_ok=True)
        (o / "files.txt").write_text("".join(f + "\n" for f in files))
        (o / "report.json").write_text(json.dumps(rep, indent=1) + "\n")
        print(json.dumps(rep))
    elif args.cmd == "build":
        eps = sorted(str(p) for p in Path(args.episodes).rglob("*.npz")) if args.episodes else []
        jpgs = sorted(str(p) for p in Path(args.jpgs).rglob("*.jpg")) if args.jpgs else []
        texts = instruction_texts(Path(args.archive_json) if args.archive_json else None)
        rec = build(args.siglip, eps, jpgs, args.out, steps=args.steps, batch=args.batch, per_ep=args.per_ep,
                    texts=texts, workers=args.workers, log=lambda s: print(s, flush=True))
        Path(args.out + ".recipe.json").write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
        print(json.dumps({"sha256": rec["sha256"], "bytes": rec["bytes"], "val_loss": rec["distill"]["val_loss"]}))
    else:
        dst = publish(args.path, json.loads(Path(args.recipe).read_text()))
        print(dst)
    return 0


if __name__ == "__main__":
    sys.exit(main())
