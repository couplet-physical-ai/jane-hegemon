"""floor.vlanet: the hand skill's network (D59, docs/concepts/vla-skill.md), shared by training and inference.

Architecture after microVLA (https://github.com/KhushiJ2911/microVLA, MIT License, (c) its authors; our reference copy
/data/jane-hegemon/vla/ref/microVLA/train.py): a pi0.5-style model. A prefix of image patches (2-3 cameras), the
instruction's word tokens and the 14 bench14 state values (256 bins each) goes through a transformer; a smaller action
expert shares attention with the prefix in every layer and predicts a chunk of `horizon` x 14 absolute bench14 joint
targets with flow matching (Euler steps at inference, the prefix keys/values cached across the steps). What we changed:

- vision: the frozen encoder asset's ViT (vla/encoder.py: 4 layers, width 192, 8 px patches, 96 px -> 12 x 12 tokens a
  camera), shared by the cameras, + a learned camera embedding and a projection to the width; `vision` = "tune"
  (fine-tuned from the asset) or "frozen";
- language: not a fixed word vocabulary (it could not read a new work order) but the asset's word table (SigLIP
  text-tower embeddings, 768-d, of a large generic vocabulary): lowercase, split on non-alphanumerics, look up, an
  unknown word -> a learned `<unk>` (counted); <= `instr_max` words; one linear projection to the width;
- state / action: 14 bench14 values normalised with the training set's q01/q99 stats. The network predicts the chunk
  relative to the current state (`action_mode` "delta": target row - state, normalised with the deltas' stats; a
  checkpoint without the field is "absolute"); Policy.chunk returns absolute joint targets (state + delta), as is.
  **No clamp of any kind on what the model returns** (the operator's rule: limits live only in the controls layer, the
  executor's capacity monitor).

Import is cheap (torch is imported on first use), so the box hook can import this module on any lane:

    pol = load_policy(ckpt_path, encoder_path, device="cuda")   # cached per (paths, device); refuses a wrong encoder
    rows = pol.chunk({"top": img, "wrist_l": img, "wrist_r": img}, state14, instruction)   # float32 [horizon, 14]
    pol.last_ms()

Checkpoint (one .pt, `torch.save` of plain containers, loaded with weights_only=True): {"format": "jh-vla-ckpt/1",
"model": cfg, "state_dict": EMA weights, "norm": {"state", "action": {"center", "scale"}}, "encoder_sha256", "chunk":
{"horizon", "execute", "action_hz"}, "cams", "px", "instr_max", "metrics"}.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import threading
import time

CKPT_FORMAT = "jh-vla-ckpt/1"
ENCODER_FORMAT = "jh-vla-encoder/1"
STATE_DIM = ACTION_DIM = 14
TEXT_DIM = 768
INSTR_MAX = 64
WORD_SPLIT = re.compile(r"[^0-9a-z]+")

_T = None   # torch, nn, F once imported


def _torch():
    global _T
    if _T is None:
        import torch  # noqa: PLC0415
        from torch import nn  # noqa: PLC0415
        import torch.nn.functional as F  # noqa: PLC0415
        _T = (torch, nn, F)
    return _T


def default_cfg(**over) -> dict:
    """The network's shape. `over` takes the candidate's model knobs (vla/key.py CONFIG_DEFAULTS["model"])."""
    c = {"cams": ["top", "wrist_l", "wrist_r"], "px": 96, "patch": 8, "vit_width": 192, "vit_depth": 4, "vit_heads": 3,
         "width": 256, "layers": 6, "heads": 4, "head_dim": 64, "expert_width": 128, "horizon": 16,
         "state_dim": STATE_DIM, "action_dim": ACTION_DIM, "text_dim": TEXT_DIM, "instr_max": INSTR_MAX,
         "flow_steps": 10, "vision": "tune", "action_mode": "delta"}
    for k, v in over.items():
        if k in c:
            c[k] = list(v) if isinstance(v, (list, tuple)) else v
    c["mlp"] = 4 * int(c["width"])
    c["expert_mlp"] = 4 * int(c["expert_width"])
    return c


# ------------------------------------------------------------------------------------------------ words
def words(text: str) -> list[str]:
    """The instruction's words: lowercase, split on anything that is not a letter or a digit."""
    return [w for w in WORD_SPLIT.split(str(text).lower()) if w]


def word_index(encoder: dict) -> dict:
    idx = encoder.get("_index")
    if idx is None:
        idx = {w: i for i, w in enumerate(encoder["words"])}
        encoder["_index"] = idx
    return idx


def word_tokens(encoder: dict, text: str, instr_max: int = INSTR_MAX) -> tuple:
    """(vectors float32 [L, 768] (an unknown word: a zero row; the model substitutes its learned <unk>),
    unknown_count). L = min(words, instr_max)."""
    np = _np()
    ids, unk = word_ids(encoder, text, instr_max)
    table = encoder["word_vecs"]
    out = np.zeros((len(ids), int(table.shape[1])), dtype=np.float32)
    for j, i in enumerate(ids):
        if i >= 0:
            out[j] = table[i].float().numpy() if hasattr(table, "float") else table[i]
    return out, unk


def word_ids(encoder: dict, text: str, instr_max: int = INSTR_MAX) -> tuple:
    """([table row or -1 for unknown] of the first `instr_max` words, unknown words among them)."""
    idx = word_index(encoder)
    ids = [idx.get(w, -1) for w in words(text)][:instr_max]
    return ids, sum(1 for i in ids if i < 0)


def _np():
    import numpy as np  # noqa: PLC0415
    return np


# ------------------------------------------------------------------------------------------------ the encoder asset
def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


_ENC_CACHE: dict = {}


def load_encoder(path, want_sha256: str | None = None) -> dict:
    """The frozen encoder asset (vla/encoder.py): {"format", "name", "vit": {cfg}, "vit_state": {...}, "words": [...],
    "word_vecs": fp16 [V, 768], "recipe": {...}, "sha256"}. Refuses a file whose sha256 is not `want_sha256`."""
    torch, _, _ = _torch()
    st = os.stat(path)
    key = (os.path.realpath(path), st.st_size, st.st_mtime_ns)
    enc = _ENC_CACHE.get(key)
    if enc is None:
        sha = sha256_file(path)
        enc = torch.load(path, map_location="cpu", weights_only=True)
        if enc.get("format") != ENCODER_FORMAT:
            raise ValueError(f"{path}: not a {ENCODER_FORMAT} file")
        enc["sha256"] = sha
        _ENC_CACHE[key] = enc
    if want_sha256 is not None and enc["sha256"] != want_sha256:
        raise ValueError(f"encoder {path}: sha256 {enc['sha256'][:12]} is not the checkpoint's {want_sha256[:12]} "
                         "(refused: the model was trained on another encoder)")
    return enc


# ------------------------------------------------------------------------------------------------ the network
def _build_classes():
    torch, nn, F = _torch()

    class RMSNorm(nn.Module):
        def __init__(self, width: int, adaptive: bool = False):
            super().__init__()
            self.modulation = nn.Linear(width, 3 * width) if adaptive else None
            if adaptive:
                nn.init.zeros_(self.modulation.weight)
                nn.init.zeros_(self.modulation.bias)
            else:
                self.scale = nn.Parameter(torch.zeros(width))

        def forward(self, x, cond=None):
            y = x.float() * torch.rsqrt(x.float().square().mean(-1, keepdim=True) + 1e-6)
            if self.modulation is None:
                return (y * (1 + self.scale)).to(x.dtype), None
            scale, shift, gate = self.modulation(cond)[:, None].chunk(3, -1)
            return (y * (1 + scale) + shift).to(x.dtype), gate

    class GeGLU(nn.Module):
        def __init__(self, width: int, hidden: int):
            super().__init__()
            self.up = nn.Linear(width, 2 * hidden, bias=False)
            self.down = nn.Linear(hidden, width, bias=False)

        def forward(self, x):
            gate, value = self.up(x).chunk(2, -1)
            return self.down(F.gelu(gate, approximate="tanh") * value)

    class ViT(nn.Module):
        """The encoder asset's student ViT (patch -> + position -> pre-norm blocks -> LayerNorm): [B,3,px,px] uint8 ->
        [B, (px/patch)^2, vit_width]. The same module class distillation trains (vla/encoder.py)."""
        def __init__(self, px: int, patch: int, width: int, depth: int, heads: int):
            super().__init__()
            self.patch = nn.Conv2d(3, width, patch, stride=patch)
            self.position = nn.Parameter(torch.randn(1, (px // patch) ** 2, width) * 0.02)
            self.blocks = nn.ModuleList([
                nn.TransformerEncoderLayer(width, heads, 4 * width, dropout=0, activation="gelu", batch_first=True,
                                           norm_first=True) for _ in range(depth)])
            self.norm = nn.LayerNorm(width)

        def forward(self, images):
            x = images.float().div(127.5).sub(1)
            x = self.patch(x).flatten(2).transpose(1, 2) + self.position
            for block in self.blocks:
                x = block(x)
            return self.norm(x)

    def attention_mask(prefix_valid, horizon: int):
        b, p = prefix_valid.shape
        valid = F.pad(prefix_valid, (0, horizon), value=True)
        group = torch.arange(p + horizon, device=valid.device) >= p
        allowed = group[:, None] >= group[None, :]
        return (allowed[None] & valid[:, None, :])[:, None]

    def rope(x, positions):
        freq = 10000 ** (-torch.arange(0, x.shape[-1], 2, device=x.device).float() / x.shape[-1])
        angle = positions[:, None, :, None].float() * freq
        left, right = x.float().chunk(2, -1)
        return torch.cat((left * angle.cos() - right * angle.sin(),
                          right * angle.cos() + left * angle.sin()), -1).to(x.dtype)

    class Expert(nn.Module):
        def __init__(self, width: int, hidden: int, heads: int, head_dim: int, adaptive: bool):
            super().__init__()
            self.heads, self.head_dim = heads, head_dim
            self.attn_norm = RMSNorm(width, adaptive)
            self.ffn_norm = RMSNorm(width, adaptive)
            self.qkv = nn.Linear(width, (heads + 2) * head_dim, bias=False)
            self.out = nn.Linear(heads * head_dim, width, bias=False)
            self.ffn = GeGLU(width, hidden)

        def prepare(self, x, pos, cond):
            normed, gate = self.attn_norm(x, cond)
            q, k, v = self.qkv(normed).split([self.heads * self.head_dim, self.head_dim, self.head_dim], -1)
            q = q.unflatten(-1, (self.heads, self.head_dim)).transpose(1, 2)
            k, v = k[:, None], v[:, None]
            return rope(q, pos), rope(k, pos), v, gate

        def finish(self, x, attended, gate, cond):
            update = self.out(attended.transpose(1, 2).flatten(2))
            x = x + (update if gate is None else gate * update)
            normed, gate = self.ffn_norm(x, cond)
            update = self.ffn(normed)
            return x + (update if gate is None else gate * update)

    class JointBlock(nn.Module):
        def __init__(self, c: dict):
            super().__init__()
            self.prefix = Expert(c["width"], c["mlp"], c["heads"], c["head_dim"], False)
            self.action = Expert(c["expert_width"], c["expert_mlp"], c["heads"], c["head_dim"], True)

        def forward(self, p, a, mask, ppos, apos, cond, cache=None):
            parts = []
            if p is not None:
                parts.append(self.prefix.prepare(p, ppos, None))
            if a is not None:
                parts.append(self.action.prepare(a, apos, cond))
            q, k, v = (torch.cat([part[i] for part in parts], dim=2) for i in range(3))
            if cache is not None:
                k, v = torch.cat((cache[0], k), 2), torch.cat((cache[1], v), 2)
            attended = F.scaled_dot_product_attention(q, k.expand(-1, q.shape[1], -1, -1),
                                                      v.expand(-1, q.shape[1], -1, -1), attn_mask=mask)
            offset = 0
            if p is not None:
                offset = p.shape[1]
                p = self.prefix.finish(p, attended[:, :, :offset], parts[0][3], None)
            if a is not None:
                a = self.action.finish(a, attended[:, :, offset:], parts[-1][3], cond)
            return p, a, (k, v)

    class HandNet(nn.Module):
        """Inputs: images uint8 [B, C, 3, px, px] (C = len(cams), in cfg order), state float [B, 14] (normalised),
        words float [B, L, 768] + wmask int [B, L] (0 pad, 1 known, 2 unknown -> <unk>), noisy actions [B, H, 14]
        (normalised), t [B]. Output: the flow velocity [B, H, 14]."""
        def __init__(self, c: dict):
            super().__init__()
            self.cfg = dict(c)
            self.vision = ViT(c["px"], c["patch"], c["vit_width"], c["vit_depth"], c["vit_heads"])
            self.vision_proj = nn.Linear(c["vit_width"], c["width"])
            ncam = len(c["cams"])
            self.camera_embedding = nn.Parameter(torch.randn(ncam, 1, c["width"]) * 0.02)
            self.unk = nn.Parameter(torch.randn(c["text_dim"]) * 0.02)
            self.word_proj = nn.Linear(c["text_dim"], c["width"])
            self.word_norm = RMSNorm(c["width"])
            self.state_tokens = nn.Embedding(256 * c["state_dim"], c["width"])
            nn.init.normal_(self.state_tokens.weight, std=0.02)
            self.layers = nn.ModuleList([JointBlock(c) for _ in range(c["layers"])])
            w = c["expert_width"]
            self.time_mlp = nn.Sequential(nn.Linear(w, w), nn.SiLU(), nn.Linear(w, w), nn.SiLU())
            self.action_in = nn.Linear(c["action_dim"], w)
            self.final_norm = RMSNorm(w, True)
            self.action_out = nn.Linear(w, c["action_dim"])
            if c.get("vision") == "frozen":
                self.vision.requires_grad_(False)

        # -------------------------------------------------------------- the prefix
        def embed_words(self, words, wmask):
            x = torch.where((wmask == 2)[..., None], self.unk.to(words.dtype).expand_as(words), words)
            return self.word_norm(self.word_proj(x))[0]

        def embed_prefix(self, images, state, words, wmask):
            c = self.cfg
            b, ncam = images.shape[0], images.shape[1]
            visual = self.vision_proj(self.vision(images.flatten(0, 1))).unflatten(0, (b, ncam))
            visual = (visual + self.camera_embedding[:ncam]).flatten(1, 2)
            # state -> 256 bins a value (input tokenisation: the bins saturate at +-1 normalised; never the output)
            bins = ((state.float().clamp(-1, 1) + 1) * 128).long().clamp(max=255)
            ids = bins + 256 * torch.arange(c["state_dim"], device=state.device)
            st = self.state_tokens(ids) * math.sqrt(c["width"])
            wt = self.embed_words(words, wmask)
            p = torch.cat((visual, wt.to(visual.dtype), st.to(visual.dtype)), 1)
            valid = torch.cat((torch.ones(visual.shape[:2], dtype=torch.bool, device=visual.device), wmask != 0,
                               torch.ones(ids.shape, dtype=torch.bool, device=visual.device)), 1)
            return p, valid

        def time_condition(self, t):
            fraction = torch.linspace(0, 1, self.cfg["expert_width"] // 2, device=t.device)
            angle = t[:, None] * (2 * math.pi / (0.004 * 1000 ** fraction))
            return self.time_mlp(torch.cat((angle.sin(), angle.cos()), -1))

        def forward(self, images, state, words, wmask, noisy, t):
            p, valid = self.embed_prefix(images, state, words, wmask)
            a, cond = self.action_in(noisy), self.time_condition(t)
            pos = F.pad(valid, (0, noisy.shape[1]), value=True).long().cumsum(1) - 1
            mask = attention_mask(valid, noisy.shape[1])
            for layer in self.layers:
                p, a, _ = layer(p, a, mask, pos[:, :p.shape[1]], pos[:, p.shape[1]:], cond)
            return self.action_out(self.final_norm(a, cond)[0])

        def prefix_features(self, images, state, words, wmask):
            """The prefix transformer's output, mean-pooled over valid tokens: [B, width] (the kappa check)."""
            p, valid = self.embed_prefix(images, state, words, wmask)
            pos, mask = valid.long().cumsum(1) - 1, attention_mask(valid, 0)
            for layer in self.layers:
                p, _, _ = layer(p, None, mask, pos, pos[:, :0], None)
            m = valid[..., None].float()
            return (p.float() * m).sum(1) / m.sum(1).clamp(min=1)

        def prefix_cache(self, images, state, words, wmask):
            p, valid = self.embed_prefix(images, state, words, wmask)
            pos, cache = valid.long().cumsum(1) - 1, []
            mask = attention_mask(valid, 0)
            for layer in self.layers:
                p, _, kv = layer(p, None, mask, pos, pos[:, :0], None)
                cache.append(kv)
            return cache, valid

        def cached_velocity(self, noisy, t, cache, valid):
            a, cond = self.action_in(noisy), self.time_condition(t)
            pos = valid.sum(1)[:, None] + torch.arange(noisy.shape[1], device=noisy.device)
            mask = F.pad(valid, (0, noisy.shape[1]), value=True)[:, None, None, :]
            for layer, kv in zip(self.layers, cache):
                _, a, _ = layer(None, a, mask, pos[:, :0], pos, cond, kv)
            return self.action_out(self.final_norm(a, cond)[0])

        @torch.no_grad()
        def sample(self, images, state, words, wmask, num_steps: int = 10, noise=None, cached: bool = True):
            """Euler integration of the flow from noise (t=1) to actions (t=0): normalised [B, H, 14]."""
            x = (torch.randn(state.shape[0], self.cfg["horizon"], self.cfg["action_dim"], device=state.device)
                 if noise is None else noise.clone())
            if cached:
                cache, valid = self.prefix_cache(images, state, words, wmask)
            for step in range(num_steps):
                t = torch.full((x.shape[0],), 1 - step / num_steps, device=x.device)
                v = (self.cached_velocity(x, t, cache, valid) if cached
                     else self(images, state, words, wmask, x, t))
                x = x - v.float() / num_steps
            return x

        def loss(self, images, state, words, wmask, actions, row_mask=None, noise=None, t=None):
            """Flow matching: || v((1-t) a + t eps, t) - (eps - a) ||^2, rows weighted by `row_mask` [B, H]."""
            noise = torch.randn_like(actions) if noise is None else noise
            t = (torch.rand(actions.shape[0], device=actions.device).pow(2 / 3) * 0.999 + 0.001) if t is None else t
            noisy = t[:, None, None] * noise + (1 - t[:, None, None]) * actions
            err = (self(images, state, words, wmask, noisy, t).float() - (noise - actions)).square().mean(-1)
            if row_mask is None:
                return err.mean()
            m = row_mask.float()
            return (err * m).sum() / m.sum().clamp(min=1)

    return {"HandNet": HandNet, "ViT": ViT, "RMSNorm": RMSNorm}


_CLASSES: dict = {}


def classes() -> dict:
    if not _CLASSES:
        _CLASSES.update(_build_classes())
    return _CLASSES


def build(cfg: dict, encoder: dict | None = None):
    """A HandNet of `cfg`; with the encoder asset, its ViT is initialised from the asset's weights."""
    net = classes()["HandNet"](cfg)
    if encoder is not None:
        vit = encoder["vit"]
        for k in ("px", "patch"):
            if int(vit[k]) != int(cfg[k]):
                raise ValueError(f"encoder vit.{k} {vit[k]} != model {cfg[k]}")
        for a, b in (("width", "vit_width"), ("depth", "vit_depth"), ("heads", "vit_heads")):
            if int(vit[a]) != int(cfg[b]):
                raise ValueError(f"encoder vit.{a} {vit[a]} != model {b} {cfg[b]}")
        net.vision.load_state_dict({k: v.float() for k, v in encoder["vit_state"].items()})
    return net


def parameter_counts(net) -> dict:
    vision = sum(p.numel() for p in net.vision.parameters())
    prefix = sum(p.numel() for layer in net.layers for p in layer.prefix.parameters())
    expert = sum(p.numel() for layer in net.layers for p in layer.action.parameters())
    total = sum(p.numel() for p in net.parameters())
    trainable = sum(p.numel() for p in net.parameters() if p.requires_grad)
    return {"vision": vision, "prefix": prefix, "action_expert": expert, "other": total - vision - prefix - expert,
            "total": total, "trainable": trainable, "frozen": total - trainable}


# ------------------------------------------------------------------------------------------------ batching helpers
def text_batch(encoder: dict, texts: list, instr_max: int, device=None) -> tuple:
    """Instructions -> (words float32 [B, L, 768], wmask int64 [B, L], unknown counts). L = the longest (>= 1)."""
    torch, _, _ = _torch()
    rows = [word_ids(encoder, t, instr_max) for t in texts]
    L = max(1, max(len(ids) for ids, _ in rows))
    table = encoder["word_vecs"]
    w = torch.zeros(len(texts), L, int(table.shape[1]), dtype=torch.float32)
    m = torch.zeros(len(texts), L, dtype=torch.long)
    for b, (ids, _) in enumerate(rows):
        for j, i in enumerate(ids):
            if i >= 0:
                w[b, j] = table[i].float()
                m[b, j] = 1
            else:
                m[b, j] = 2
    if device is not None:
        w, m = w.to(device), m.to(device)
    return w, m, [u for _, u in rows]


def normalize(x, stats):
    return (x - x.new_tensor(stats["center"])) / x.new_tensor(stats["scale"])


def unnormalize(x, stats):
    return x * x.new_tensor(stats["scale"]) + x.new_tensor(stats["center"])


def to_target(act, state, mode: str):
    """Training targets from absolute action rows [B, H, 14] and the state [B, 14]: delta (rows - state) or as is."""
    return act - state[:, None, :] if mode == "delta" else act


def fit_norm(x) -> dict:
    """q01/q99 centre and half-range per column (microVLA's fit_norm); a constant column gets scale 1e-3 floor."""
    np = _np()
    x = np.asarray(x, dtype=np.float64)
    low, high = np.quantile(x, [0.01, 0.99], axis=0)
    return {"center": ((high + low) / 2).astype(np.float32).tolist(),
            "scale": np.maximum((high - low) / 2, 1e-3).astype(np.float32).tolist()}


# ------------------------------------------------------------------------------------------------ checkpoints
def save_checkpoint(path, net, state_dict: dict, norm: dict, encoder_sha256: str, chunk: dict, metrics: dict) -> str:
    """One .pt (atomic write). `state_dict` = the EMA weights (or the live weights). Returns the file's sha256."""
    torch, _, _ = _torch()
    c = net.cfg
    obj = {"format": CKPT_FORMAT, "model": dict(c),
           "state_dict": {k: v.detach().to("cpu").clone() for k, v in state_dict.items()},
           "norm": {k: {"center": [float(x) for x in v["center"]], "scale": [float(x) for x in v["scale"]]}
                    for k, v in norm.items()},
           "encoder_sha256": str(encoder_sha256),
           "chunk": {"horizon": int(chunk.get("horizon", c["horizon"])), "execute": int(chunk.get("execute", 5)),
                     "action_hz": int(chunk.get("action_hz", 15))},
           "cams": list(c["cams"]), "px": int(c["px"]), "instr_max": int(c["instr_max"]), "metrics": metrics}
    path = str(path)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        torch.save(obj, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return sha256_file(path)


def load_checkpoint(path, device: str = "cpu") -> tuple:
    """-> (HandNet in eval mode on `device` with the checkpoint's weights, the checkpoint dict)."""
    torch, _, _ = _torch()
    ck = torch.load(path, map_location="cpu", weights_only=True)
    if ck.get("format") != CKPT_FORMAT:
        raise ValueError(f"{path}: not a {CKPT_FORMAT} file")
    net = classes()["HandNet"](ck["model"])
    net.load_state_dict(ck["state_dict"])
    return net.to(device).eval(), ck


# ------------------------------------------------------------------------------------------------ the runtime API
class Policy:
    """The hand skill at run time: images + state + instruction -> `horizon` x 14 absolute bench14 joint targets."""

    def __init__(self, net, ck: dict, encoder: dict, device: str):
        torch, _, _ = _torch()
        self.net, self.ck, self.encoder, self.device = net, ck, encoder, device
        self.cams = list(ck["cams"])
        self.px = int(ck["px"])
        self.horizon = int(ck["chunk"]["horizon"])
        self.execute = int(ck["chunk"]["execute"])
        self.action_hz = int(ck["chunk"]["action_hz"])
        self.instr_max = int(ck["instr_max"])
        self.flow_steps = int(ck["model"].get("flow_steps", 10))
        self.params = sum(p.numel() for p in net.parameters())
        self.norm = ck["norm"]
        self.action_mode = ck["model"].get("action_mode", "absolute")
        self.unknown_words = 0
        self._ms = float("nan")
        self._text: dict = {}
        self._gen = torch.Generator(device="cpu").manual_seed(0)
        self._lock = threading.Lock()
        # CUDA: the whole sampler (prefix + flow steps) replayed as one CUDA graph per instruction length (the
        # network is launch-bound at batch 1); any capture failure falls back to eager for good (graph_error).
        self.use_graph = str(device).startswith("cuda")
        self.graph_error = None
        self._graphs: dict = {}

    def _words(self, instruction: str):
        hit = self._text.get(instruction)
        if hit is None:
            w, m, unk = text_batch(self.encoder, [instruction], self.instr_max, self.device)
            hit = (w, m, unk[0])
            if len(self._text) < 64:
                self._text[instruction] = hit
        return hit

    def inputs(self, images: dict, state14, instruction: str) -> tuple:
        """Preprocessing (what chunk() feeds the network): images resized to px, state normalised, words looked up."""
        torch, _, _ = _torch()
        np = _np()
        from floor import vlaio  # noqa: PLC0415
        missing = [c for c in self.cams if c not in images]
        if missing:
            raise ValueError(f"chunk: missing camera images {missing}")
        ims = np.stack([vlaio.resize(images[c], self.px) for c in self.cams])          # [C, px, px, 3]
        im = torch.from_numpy(np.ascontiguousarray(ims)).permute(0, 3, 1, 2)[None].to(self.device)
        st = torch.as_tensor(np.asarray(state14, dtype=np.float32).reshape(1, -1), device=self.device)
        if st.shape[1] != STATE_DIM:
            raise ValueError(f"chunk: want 14 state values, got {st.shape[1]}")
        w, m, unk = self._words(instruction)
        self.unknown_words = unk
        return im, normalize(st, self.norm["state"]), w, m

    def chunk(self, images: dict, state14, instruction: str, cached: bool = True):
        """images: {cam: uint8 HxWx3 (any size; resized to px here)}, state14: float bench14 -> float32 [horizon, 14]
        absolute bench14 joint targets. No clamping of any kind (the operator's rule)."""
        torch, _, _ = _torch()
        with self._lock:
            t0 = time.perf_counter()
            im, st, w, m = self.inputs(images, state14, instruction)
            noise = torch.randn(1, self.horizon, ACTION_DIM, generator=self._gen).to(self.device)
            x = None
            if cached and self.use_graph and self.graph_error is None:
                x = self._graph_sample(im, st, w, m, noise)
            if x is None:
                with torch.no_grad(), _autocast(self.device):
                    x = self.net.sample(im, st, w, m, num_steps=self.flow_steps, noise=noise, cached=cached)
            out = unnormalize(x.float(), self.norm["action"])[0].to("cpu").numpy().astype("float32")
            if self.action_mode == "delta":
                out = out + _np().asarray(state14, dtype="float32").reshape(1, -1)
            if str(self.device).startswith("cuda"):
                torch.cuda.synchronize()
            self._ms = (time.perf_counter() - t0) * 1000.0
            return out

    def _graph_sample(self, im, st, w, m, noise):
        torch, _, _ = _torch()
        key = int(w.shape[1])
        try:
            g = self._graphs.get(key)
            if g is None:
                static = [t.clone() for t in (im, st, w, m, noise)]

                def run():
                    with torch.no_grad(), torch.autocast("cuda", dtype=torch.bfloat16, cache_enabled=False):
                        return self.net.sample(*static[:4], num_steps=self.flow_steps, noise=static[4], cached=True)
                s = torch.cuda.Stream()
                s.wait_stream(torch.cuda.current_stream())
                with torch.cuda.stream(s):
                    for _ in range(2):
                        run()
                torch.cuda.current_stream().wait_stream(s)
                graph = torch.cuda.CUDAGraph()
                with torch.cuda.graph(graph):
                    out = run()
                g = self._graphs[key] = (graph, static, out)
            graph, static, out = g
            for dst, src in zip(static, (im, st, w, m, noise)):
                dst.copy_(src)
            graph.replay()
            return out.clone()
        except Exception as e:  # noqa: BLE001  (eager is always correct; the graph is only a speed-up)
            self.graph_error = f"{type(e).__name__}: {e}"[:300]
            self._graphs.clear()
            return None

    def last_ms(self) -> float:
        return self._ms


def _autocast(device):
    torch, _, _ = _torch()
    import contextlib  # noqa: PLC0415
    if str(device).startswith("cuda"):
        return torch.autocast("cuda", dtype=torch.bfloat16)
    return contextlib.nullcontext()


_POLICIES: dict = {}
_POL_LOCK = threading.Lock()


def load_policy(ckpt_path: str, encoder_path: str, device: str = "cuda") -> Policy:
    """The checkpoint + the frozen encoder asset -> a Policy, cached per (paths, device). Refuses an encoder whose
    sha256 is not the checkpoint's `encoder_sha256`."""
    key = (os.path.realpath(ckpt_path), os.path.realpath(encoder_path), str(device))
    with _POL_LOCK:
        pol = _POLICIES.get(key)
        if pol is None:
            net, ck = load_checkpoint(ckpt_path, device)
            enc = load_encoder(encoder_path, want_sha256=ck["encoder_sha256"])
            pol = Policy(net, ck, enc, device)
            _POLICIES[key] = pol
        return pol
