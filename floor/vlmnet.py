"""floor.vlmnet: the look skill's network (D61, docs/concepts/vlm-skill.md), shared by training (vlm/train/entry.py)
and inference (the box hook). One code path builds the model's input, so training and serving see the same bytes.

A pinned Hugging Face VLM (Qwen3.5-2B / -0.8B, the exam's `vlm.base`) plus a LoRA adapter. A typed question is answered
by OPTION LOG-LIKELIHOOD IN ONE PREFILL: the images (in `cams` order), then `vlm.key.prompt(q, ctx, cams)`, the chat
template with the assistant turn opened (non-thinking); the answer is one letter (A, B, ...); p = softmax over the
choice letters' logits at the answer position. No generation, except `label` (base model, <= 16 new tokens, Veil-
linted). Questions the adapter was not taught (`label`, `obstacle`, anything not in its `look.json` questions) are
answered by the BASE model (peft `disable_adapter()`), so the adapter cannot make them forget.

Frames: the logged ones are 256 px max side JPEG q88 (crystal's `_log_frames`); `prep` makes a live frame identical
(PIL resize to 256 max side with PIL's default resample, JPEG q88 round trip). The processor then sees the frame at its
own size (32 px a visual token: 48 tokens for 256 x 192), never upscaled.

Serving speed (lane GPU, RTX PRO 4500, Nov 18): the decoder and the vision tower replay CUDA graphs (GraphedDecoder,
GraphedVision; JH_VLM_GRAPHS=0 / JH_VLM_GRAPH_VISION=0 turn them off), the cameras are prepared in parallel threads
and `ask_many` encodes the shared frames once. Qwen3.5-2B + LoRA, 3 cameras at 256 px, one question: p50 37 ms (eager
63 ms). Graph vs eager on 300 held-back rows: 99.7 % the same choice, |dp| p99 0.031, no answer crossed p = 0.85.

Import is cheap (torch / transformers / peft are imported on first use), so any lane can import this module:

    look = load(base_dir, adapter_dir, device="cuda")        # cached per process; the adapter sha256 checked once
    look.ask("monitor", {"top": rgb, "wrist_l": jpeg_bytes}, {"task": ..., "stage": ...})
        -> {"choice": "CONTINUE", "p": 0.97, "probs": {...}, "ms": 21.4}
    look.ask_many([("monitor", ctx), ("hand", ctx)], frames)  # several questions on the same frames, one batch
    look.label(frames) -> str | None                         # base model, short text, None if the Veil lint hits

Adapter dir (written by vlm/train/entry.py): adapter_model.safetensors, adapter_config.json (peft), look.json
{"format": "jh-vlm-adapter/1", "questions", "base_sha256", "config_sha256", "cams", "px"}. Its sha256 is
`adapter_sha256(dir)`: the sha256 of the canonical JSON {file: sha256} of its files.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
import threading
import time
from pathlib import Path

try:   # the repo layout (floor/ next to vlm/); the SageMaker code tarball has the same layout
    from vlm import key as K
except ImportError:   # pragma: no cover
    K = None

LOG_PX = 256            # crystal's log_side: the frames Jev saw and the dataset holds
JPEG_Q = 88
TOKEN_PX = 32           # Qwen3.5: 16 px patches, 2 x 2 merge -> 32 px a visual token
MIN_PIXELS = TOKEN_PX * TOKEN_PX
LABEL_TOKENS = 16
META_FILE = "look.json"
ADAPTER_FORMAT = "jh-vlm-adapter/1"


# ------------------------------------------------------------------------------------------------ pure helpers
def letters(q: str) -> list[str]:
    """The answer letters of a choice question, in choice order."""
    return [a for a, _ in K.options(q)]


def softmax(xs) -> list[float]:
    m = max(xs)
    e = [math.exp(x - m) for x in xs]
    s = sum(e)
    return [v / s for v in e]


def answer(q: str, logits) -> dict:
    """Choice-letter logits (in choice order) -> {"choice", "p", "probs"}."""
    ch = K.QUESTIONS[q]["choices"]
    p = softmax([float(x) for x in logits][:len(ch)])
    i = max(range(len(ch)), key=lambda j: p[j])
    return {"choice": ch[i], "p": p[i], "probs": dict(zip(ch, p))}


def size_kwargs(px: int = LOG_PX) -> dict:
    """The image processor's size: never upscale (the default min is 256 x 256 px), at most px x px pixels."""
    return {"size": {"shortest_edge": MIN_PIXELS, "longest_edge": int(px) * int(px)}}


def order_cams(cams, available) -> list[str]:
    """The cameras to show: `cams` (default all) that are available, in vlm.key.CAMS order; top is required."""
    want = list(cams) if cams else list(K.CAMS)
    out = [c for c in K.CAMS if c in want and c in available]
    if "top" not in out:
        raise ValueError(f"look: the top camera is required (have {sorted(available)})")
    return out


def messages(q: str, ctx: dict | None, cams) -> list[dict]:
    """The chat: one user turn, the images then the prompt."""
    return [{"role": "user", "content": [*({"type": "image"} for _ in cams),
                                         {"type": "text", "text": K.prompt(q, ctx, tuple(cams))}]}]


def adapter_sha256(path) -> str:
    """sha256 of the canonical JSON {relative file: sha256(file)} of an adapter dir (subdirs included)."""
    root = Path(path)
    files = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            files[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def snapshot_dir(path) -> Path:
    """A Hugging Face snapshot dir: `path` itself or its single subdir holding config.json."""
    p = Path(path)
    if (p / "config.json").exists():
        return p
    subs = [d for d in sorted(p.iterdir()) if d.is_dir() and (d / "config.json").exists()] if p.is_dir() else []
    if len(subs) != 1:
        raise FileNotFoundError(f"{p}: no Hugging Face snapshot (config.json) here or in exactly one subdir")
    return subs[0]


# ------------------------------------------------------------------------------------------------ frames
def prep(frame, px: int = LOG_PX):
    """A frame -> the PIL RGB image the model sees, made exactly like the lab's logger: HxWx3 uint8 (or a PIL image)
    is resized to px max side (PIL's default resample, only if larger) and round-tripped through JPEG q88; JPEG/PNG
    bytes no larger than px are decoded as they are (a logged frame), larger ones go the same way as an array."""
    from PIL import Image
    if isinstance(frame, (bytes, bytearray, memoryview)):
        im = Image.open(io.BytesIO(bytes(frame)))
        im.load()
        im = im.convert("RGB")
        if max(im.size) <= px:
            return im
    elif hasattr(frame, "size") and hasattr(frame, "convert") and not hasattr(frame, "shape"):
        im = frame.convert("RGB")
    else:
        import numpy as np
        im = Image.fromarray(np.asarray(frame)[..., :3].astype(np.uint8))
    s = float(px) / max(im.size)
    if s < 1:
        im = im.resize((max(1, int(im.size[0] * s)), max(1, int(im.size[1] * s))))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=JPEG_Q)
    out = Image.open(io.BytesIO(buf.getvalue()))
    out.load()
    return out.convert("RGB")


# ------------------------------------------------------------------------------------------------ the model
def letter_ids(tokenizer) -> list[int]:
    """Token ids of 'A'..'H' (each must be exactly one token, else ValueError)."""
    out = []
    for a in K.LETTERS:
        ids = tokenizer.encode(a, add_special_tokens=False)
        if len(ids) != 1:
            raise ValueError(f"letter {a!r} is {len(ids)} tokens in this tokenizer")
        out.append(ids[0])
    return out


def load_processor(base: Path):
    from transformers import AutoProcessor
    proc = AutoProcessor.from_pretrained(str(base))
    proc.tokenizer.padding_side = "left"     # the answer position is the last one in every row
    return proc


def encode(proc, items, px: int = LOG_PX):
    """items: [(q, ctx, cams, [PIL images in cams order])] -> the processor's batch (left padded, torch tensors)."""
    texts, images = [], []
    for q, ctx, cams, ims in items:
        texts.append(proc.apply_chat_template(messages(q, ctx, cams), add_generation_prompt=True,
                                              enable_thinking=False, tokenize=False))
        images.extend(ims)
    return proc(text=texts, images=images, return_tensors="pt", padding=True, images_kwargs=size_kwargs(px))


def letter_logits(model, batch, ids):
    """One prefill -> [B, len(LETTERS)] float32 logits of the letters at the answer (last) position."""
    import torch
    out = model(**batch, logits_to_keep=1, use_cache=False)
    return out.logits[:, -1, :].float()[:, torch.as_tensor(ids, device=out.logits.device)]


_POOL = None


def _pool():
    global _POOL
    if _POOL is None:
        from concurrent.futures import ThreadPoolExecutor
        _POOL = ThreadPoolExecutor(max_workers=len(K.CAMS), thread_name_prefix="look-prep")
    return _POOL


class Look:
    """The loaded look skill on one device. Thread-safe (one lock around the GPU)."""

    def __init__(self, model, proc, meta: dict, device: str, sha256: str | None, px: int = LOG_PX):
        self.model, self.proc, self.meta, self.device, self.sha256, self.px = model, proc, meta, device, sha256, px
        self.questions = set(meta.get("questions") or [])     # answered with the adapter; the rest by the base
        self.cams = list(meta.get("cams") or K.CAMS)
        self.ids = letter_ids(proc.tokenizer)
        self.has_adapter = hasattr(model, "disable_adapter") and bool(self.questions)
        self._lock = threading.Lock()

    def _frames(self, frames: dict, cams) -> tuple[list[str], list]:
        cs = order_cams(cams or self.cams, frames)
        if len(cs) == 1:
            return cs, [prep(frames[cs[0]], self.px)]
        return cs, list(_pool().map(lambda c: prep(frames[c], self.px), cs))   # PIL releases the GIL

    def _run(self, items, tuned: bool, batch=None):
        """The forward pass of one group (under the GPU lock). `batch`: encode(items) already built by the caller
        (ask_many builds it before taking the lock: the processor is CPU work, D76)."""
        import torch
        batch = (batch if batch is not None else encode(self.proc, items, self.px)).to(self.device)
        gv = getattr(vision_model(self.model).forward, "__self__", None)
        if isinstance(gv, GraphedVision) and len(items) > 1:
            gv.repeat = len(items)          # every item carries the same frames (ask_many)
        with torch.inference_mode():
            if tuned or not self.has_adapter:
                return letter_logits(self.model, batch, self.ids).cpu().tolist()
            with self.model.disable_adapter():
                return letter_logits(self.model, batch, self.ids).cpu().tolist()

    def ask_many(self, qs, frames: dict, cams=None) -> list[dict]:
        """[(q, ctx)] on the same frames -> [{"choice", "p", "probs", "ms", "tuned"}] (ms = the whole call)."""
        import torch
        t0 = time.perf_counter()
        for q, _ in qs:
            if q not in K.QUESTIONS or not K.QUESTIONS[q]["choices"]:
                raise ValueError(f"look: {q!r} is not a choice question")
        cs, ims = self._frames(frames, cams)
        res: list = [None] * len(qs)
        groups = []     # the processor's CPU work (tokens, image patches) before the GPU lock: another caller's GPU
        for tuned in (True, False):     # work overlaps it (one look server serves every lane of a box, D76)
            idx = [i for i, (q, _) in enumerate(qs) if (q in self.questions) == tuned]
            if idx:
                items = [(qs[i][0], qs[i][1], cs, ims) for i in idx]
                groups.append((tuned, idx, items, encode(self.proc, items, self.px)))
        with self._lock:
            for tuned, idx, items, batch in groups:
                logits = self._run(items, tuned, batch)
                for i, lg in zip(idx, logits):
                    res[i] = {**answer(qs[i][0], lg), "tuned": tuned and self.has_adapter}
            if str(self.device).startswith("cuda"):
                torch.cuda.synchronize()
        ms = round((time.perf_counter() - t0) * 1000, 2)
        for r in res:
            r["ms"] = ms
        return res

    def ask(self, q: str, frames: dict, ctx: dict | None = None, cams=None) -> dict:
        return self.ask_many([(q, ctx or {})], frames, cams)[0]

    def label(self, frames: dict, ctx: dict | None = None, cams=("top",)) -> str | None:
        """The base model's short reading of the item's label (<= 16 new tokens). None when the text would carry a
        Veil word (veil.core.lint) or is empty."""
        import torch
        cs, ims = self._frames(frames, cams)
        text = self.proc.apply_chat_template(messages("label", ctx, cs), add_generation_prompt=True,
                                             enable_thinking=False, tokenize=False)
        batch = self.proc(text=[text], images=ims, return_tensors="pt", images_kwargs=size_kwargs(self.px)).to(self.device)
        with self._lock, torch.inference_mode():
            ctxm = self.model.disable_adapter() if self.has_adapter else _null()
            with ctxm:
                out = self.model.generate(**batch, max_new_tokens=LABEL_TOKENS, do_sample=False)
        s = self.proc.tokenizer.decode(out[0, batch["input_ids"].shape[1]:], skip_special_tokens=True).strip()
        s = " ".join(s.split())
        if not s:
            return None
        try:
            from veil import core as VC
            if VC.lint(s):
                return None
        except ImportError:   # pragma: no cover - the box bundle always has veil/
            return None
        return s


# ------------------------------------------------------------------------------------------------ CUDA graphs
GRAPH_BUCKET = 32        # the decoder's sequence length is right-padded (masked) to a multiple of this (one graph per length)


def _lora_disabled(model) -> bool:
    for mod in model.modules():
        if hasattr(mod, "disable_adapters") and hasattr(mod, "lora_A"):
            return bool(mod.disable_adapters)
    return True


def _active_adapter(model) -> str | None:
    """The peft model's active adapter name (one look server holds several adapters, floor/lookserve.py: a graph
    captured with one adapter's LoRA weights must never replay for another). None without peft or with several."""
    try:
        a = getattr(model, "active_adapter", None)
    except Exception:  # noqa: BLE001 - peft raises when several adapters are active at once
        return None
    return a if isinstance(a, str) else None


class GraphedDecoder:
    """Serving only: the language model's decoder stack (all layers + the final norm) replayed from CUDA graphs, one
    per (batch, padded length, adapter on/off and which adapter, mask kind). The eager prefill of a 0.8-2B model here is bound by CPU
    kernel launches (~1,500 a call: ~10 ms of GPU work took ~40 ms); a graph replays them in one launch. Inputs are
    right-padded with masked zeros to the bucket; every layer is causal, so positions < L (the answer position
    included) do not depend on the padding. The vision tower, the rotary/mask set-up and the readout stay eager. Anything else (training,
    a cache, generation) goes to the original forward."""

    def __init__(self, peft_or_model, lm, max_graphs: int = 64):
        import torch
        self.root, self.lm, self.orig = peft_or_model, lm, lm.forward
        self.graphs: dict = {}
        self.max_graphs = max_graphs
        self.pool = torch.cuda.graph_pool_handle()
        self.replays = 0
        lm.forward = self.forward

    def _masks(self, h, attention_mask, position_ids):
        from transformers.masking_utils import create_causal_mask
        lm = self.lm
        text_pos, pos = (position_ids[0], position_ids[1:]) if position_ids.shape[0] == 4 else (None, position_ids)
        causal = create_causal_mask(config=lm.config, inputs_embeds=h, attention_mask=attention_mask,
                                    past_key_values=None, position_ids=text_pos)
        linear = lm._update_linear_attn_mask(attention_mask, None)
        cos, sin = lm.rotary_emb(h, pos)
        return text_pos, causal, linear, cos, sin

    def _layers(self, h, cos, sin, causal, linear, text_pos):
        lm = self.lm
        for i, layer in enumerate(lm.layers[: lm.config.num_hidden_layers]):
            m = linear if lm.config.layer_types[i] == "linear_attention" else causal
            h = layer(h, position_embeddings=(cos, sin), attention_mask=m, position_ids=text_pos,
                      past_key_values=None, use_cache=False)
        return lm.norm(h)

    def forward(self, input_ids=None, attention_mask=None, position_ids=None, past_key_values=None,
                inputs_embeds=None, use_cache=None, **kw):
        import torch
        import torch.nn.functional as F
        if (self.lm.training or torch.is_grad_enabled() or past_key_values is not None or use_cache
                or inputs_embeds is None or position_ids is None or position_ids.ndim != 3
                or position_ids.shape[0] not in (3, 4) or attention_mask is None or attention_mask.ndim != 2):
            return self.orig(input_ids=input_ids, attention_mask=attention_mask, position_ids=position_ids,
                             past_key_values=past_key_values, inputs_embeds=inputs_embeds, use_cache=use_cache, **kw)
        B, L, _ = inputs_embeds.shape
        Lb = -(-L // GRAPH_BUCKET) * GRAPH_BUCKET
        pad = Lb - L
        h = F.pad(inputs_embeds, (0, 0, 0, pad))      # right padding: causal layers never see it at positions < L
        am = F.pad(attention_mask, (0, pad))
        pos = F.pad(position_ids, (0, pad))
        text_pos, causal, linear, cos, sin = self._masks(h, am, pos)
        off = _lora_disabled(self.root)
        key = (B, Lb, off, None if off else _active_adapter(self.root), causal is None, linear is None,
               text_pos is None, None if causal is None else (tuple(causal.shape), causal.dtype))
        g = self.graphs.get(key)
        if g is None:
            if len(self.graphs) >= self.max_graphs:
                return self.orig(input_ids=None, attention_mask=attention_mask, position_ids=position_ids,
                                 inputs_embeds=inputs_embeds, use_cache=False, **kw)
            static = {"h": h.clone(), "cos": cos.clone(), "sin": sin.clone(),
                      "text_pos": None if text_pos is None else text_pos.clone(),
                      "causal": None if causal is None else causal.clone(),
                      "linear": None if linear is None else linear.clone()}
            s = torch.cuda.Stream()
            s.wait_stream(torch.cuda.current_stream())
            with torch.cuda.stream(s):
                for _ in range(3):      # warm-up (triton autotune, allocator) outside the capture
                    self._layers(static["h"], static["cos"], static["sin"], static["causal"], static["linear"],
                                 static["text_pos"])
            torch.cuda.current_stream().wait_stream(s)
            graph = torch.cuda.CUDAGraph()
            with torch.cuda.graph(graph, pool=self.pool):
                out = self._layers(static["h"], static["cos"], static["sin"], static["causal"], static["linear"],
                                   static["text_pos"])
            g = self.graphs[key] = (graph, static, out)
        graph, static, out = g
        static["h"].copy_(h)
        static["cos"].copy_(cos)
        static["sin"].copy_(sin)
        if text_pos is not None:
            static["text_pos"].copy_(text_pos)
        if causal is not None:
            static["causal"].copy_(causal)
        if linear is not None:
            static["linear"].copy_(linear)
        graph.replay()
        self.replays += 1
        from transformers.modeling_outputs import BaseModelOutputWithPast
        return BaseModelOutputWithPast(last_hidden_state=out[:, :L].clone(), past_key_values=None)


class GraphedVision:
    """Serving only: the vision tower's blocks + merger replayed from a CUDA graph per image-grid layout (the logged
    frames are all 256 x 192, so one or two layouts in practice). The patch embedding, position embeddings and rotary
    set-up stay eager; cu_seqlens is kept on the CPU, so the per-image attention split needs no device sync (and can be
    captured). Anything else (training, output recording) goes to the original forward."""

    def __init__(self, vm, pool, max_graphs: int = 16, root=None):
        import sys as _sys
        self.vm, self.orig, self.pool, self.max_graphs = vm, vm.forward, pool, max_graphs
        self.root = root        # the peft model: an adapter that tunes the merger (tune_connector) wraps it per adapter
        self.mod = _sys.modules[type(vm).__module__]
        self.graphs: dict = {}
        self.replays = 0
        self.repeat = 1         # set by Look for one call: the batch repeats the same frames this many times
        vm.forward = self.forward

    def _prefix(self, pixels, grid_thw):
        import torch
        vm, mod = self.vm, self.mod
        idx, w = mod.get_vision_bilinear_indices_and_weights(grid_thw, num_grid_per_side=vm.num_grid_per_side,
                                                              spatial_merge_size=vm.config.spatial_merge_size)
        pos_ids = mod.get_vision_position_ids(grid_thw, vm.spatial_merge_size)
        h = vm.patch_embed(pixels)
        h = h + (vm.pos_embed(idx) * w[:, :, None]).sum(0).to(h.dtype)
        rot = vm.rotary_pos_emb(pos_ids).reshape(h.shape[0], -1)
        emb = torch.cat((rot, rot), dim=-1)
        return h.reshape(h.shape[0], -1), emb.cos(), emb.sin()

    def _blocks(self, h, cos, sin, cu):
        for blk in self.vm.blocks:
            h = blk(h, cu_seqlens=cu, position_embeddings=(cos, sin))
        return h, self.vm.merger(h)

    def forward(self, hidden_states, grid_thw=None, **kw):
        import torch
        rep = int(self.repeat or 1)
        self.repeat = 1
        if (self.vm.training or torch.is_grad_enabled() or grid_thw is None
                or set(kw) - {"return_dict", "use_cache"} or kw.get("return_dict") is False):
            return self.orig(hidden_states, grid_thw=grid_thw, **kw)
        if rep > 1:     # ask_many: the same frames for every question; encode them once, tile the result
            if grid_thw.shape[0] % rep or hidden_states.shape[0] % rep:
                rep = 1
            else:
                hidden_states, grid_thw = hidden_states[: hidden_states.shape[0] // rep], grid_thw[: grid_thw.shape[0] // rep]
        out = self._run(hidden_states, grid_thw, kw)
        if rep > 1:
            from transformers.modeling_outputs import BaseModelOutputWithPooling
            return BaseModelOutputWithPooling(last_hidden_state=out.last_hidden_state.repeat(rep, 1),
                                              pooler_output=out.pooler_output.repeat(rep, 1))
        return out

    def _run(self, hidden_states, grid_thw, kw):
        import torch
        key = tuple(int(x) for x in grid_thw.flatten().tolist())
        if self.root is not None and type(self.vm.merger).__name__ == "ModulesToSaveWrapper":
            # a merger copy per adapter (tune_connector): a graph captured with one copy never replays for another,
            # nor for the base (adapter disabled); one look server holds several adapters (floor/lookserve.py)
            off = _lora_disabled(self.root)
            key = (*key, off, None if off else _active_adapter(self.root))
        h, cos, sin = self._prefix(hidden_states, grid_thw)
        g = self.graphs.get(key)
        if g is None:
            if len(self.graphs) >= self.max_graphs:
                return self.orig(hidden_states, grid_thw=grid_thw, **kw)
            cu = self.mod.get_vision_cu_seqlens(grid_thw).cpu()
            static = {"h": h.clone(), "cos": cos.clone(), "sin": sin.clone()}
            s = torch.cuda.Stream()
            s.wait_stream(torch.cuda.current_stream())
            with torch.cuda.stream(s):
                for _ in range(3):
                    self._blocks(static["h"], static["cos"], static["sin"], cu)
            torch.cuda.current_stream().wait_stream(s)
            graph = torch.cuda.CUDAGraph()
            with torch.cuda.graph(graph, pool=self.pool):
                out = self._blocks(static["h"], static["cos"], static["sin"], cu)
            g = self.graphs[key] = (graph, static, out)
        graph, static, (hid, merged) = g
        static["h"].copy_(h)
        static["cos"].copy_(cos)
        static["sin"].copy_(sin)
        graph.replay()
        self.replays += 1
        from transformers.modeling_outputs import BaseModelOutputWithPooling
        return BaseModelOutputWithPooling(last_hidden_state=hid.clone(), pooler_output=merged.clone())


def vision_model(model):
    inner = model.get_base_model() if hasattr(model, "get_base_model") else model
    return inner.model.visual


def language_model(model):
    """The decoder module (Qwen3_5TextModel) under a peft or a plain model."""
    inner = model.get_base_model() if hasattr(model, "get_base_model") else model
    return inner.model.language_model


class _null:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


_CACHE: dict = {}
_CACHE_LOCK = threading.Lock()


def load_model(base, device: str = "cuda", dtype: str = "bfloat16"):
    import torch
    from transformers import AutoModelForImageTextToText
    m = AutoModelForImageTextToText.from_pretrained(str(base), dtype=getattr(torch, dtype), attn_implementation="sdpa")
    return m.to(device)


def load(base_dir, adapter_path=None, device: str = "cuda", sha256: str | None = None, px: int = LOG_PX,
         graphs: bool | None = None) -> Look:
    """The look skill: base snapshot (+ adapter dir), cached per (paths, device, px, graphs). With `sha256` the adapter
    dir's adapter_sha256 must match (checked once, at load); a mismatch is a ValueError. `graphs` (default: on for
    cuda, JH_VLM_GRAPHS=0 turns it off): the decoder replayed from CUDA graphs (GraphedDecoder)."""
    if graphs is None:
        graphs = str(device).startswith("cuda") and os.environ.get("JH_VLM_GRAPHS", "1") != "0"
    key = (str(base_dir), str(adapter_path or ""), device, sha256, px, graphs)
    with _CACHE_LOCK:
        if key in _CACHE:
            return _CACHE[key]
        base = snapshot_dir(base_dir)
        meta, sha = {}, None
        if adapter_path:
            sha = adapter_sha256(adapter_path)
            if sha256 and sha != sha256:
                raise ValueError(f"look: adapter sha256 {sha} != the expected {sha256}")
            mp = Path(adapter_path) / META_FILE
            meta = json.loads(mp.read_text()) if mp.exists() else {}
        model = load_model(base, device)
        if adapter_path:
            from peft import PeftModel
            model = PeftModel.from_pretrained(model, str(adapter_path))
        model.eval()
        if graphs:
            gd = GraphedDecoder(model, language_model(model))
            if os.environ.get("JH_VLM_GRAPH_VISION", "1") != "0":
                GraphedVision(vision_model(model), gd.pool, root=model)
        look = Look(model, load_processor(base), meta, device, sha, px)
        _CACHE[key] = look
        return look


def env_info() -> dict:
    """Library versions for the records (metrics.json, bench)."""
    out = {}
    for mod in ("torch", "transformers", "peft", "accelerate", "fla", "PIL"):
        try:
            out[mod] = __import__(mod).__version__
        except Exception:   # noqa: BLE001
            out[mod] = None
    try:
        import torch
        out["cuda"] = torch.version.cuda
        out["gpu"] = torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
    except Exception:   # noqa: BLE001
        pass
    out["python"] = os.sys.version.split()[0]
    return out
