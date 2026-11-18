"""A trivial SageMaker script-mode entry that proves the look skill's job plumbing end to end (D61 smoke).

Runs inside the training job (via the generated shim): lists and hashes its input channels, checks the hyperparameters
(every value a JSON string), checks network isolation (no DNS, no outbound TCP), imports vlm.key from the code tarball,
reads the GPU name if torch is there, and writes the contract's outputs to /opt/ml/model: a fake adapter
(adapter/adapter_model.safetensors + adapter_config.json), metrics.json, evaluate.json and adapter.sha256. Exit 1 if the
network is reachable or a channel's bytes do not match its sha256 (outputs are still written for the record).
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import sys
import time

ML = os.environ.get("SM_ML_ROOT", "/opt/ml")


def _sha(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def channels(root: str) -> dict:
    out = {}
    if not os.path.isdir(root):
        return out
    for ch in sorted(os.listdir(root)):
        files = {}
        for dp, _, fs in os.walk(os.path.join(root, ch)):
            for f in sorted(fs):
                p = os.path.join(dp, f)
                files[os.path.relpath(p, os.path.join(root, ch))] = {"bytes": os.path.getsize(p), "sha256": _sha(p)}
        out[ch] = files
    return out


def network() -> dict:
    if os.environ.get("JH_PROBE_SKIP_NET"):     # local tests only (never set in a job)
        return {"dns": "skipped", "tcp": "skipped", "isolated": None}
    res = {}
    try:
        socket.setdefaulttimeout(3)
        socket.getaddrinfo("s3.amazonaws.com", 443)
        res["dns"] = "resolved"
    except OSError as e:
        res["dns"] = f"blocked: {type(e).__name__}"
    try:
        s = socket.create_connection(("1.1.1.1", 443), timeout=3)
        s.close()
        res["tcp"] = "connected"
    except OSError as e:
        res["tcp"] = f"blocked: {type(e).__name__}"
    res["isolated"] = res["dns"] != "resolved" and res["tcp"] != "connected"
    return res


def gpu() -> dict:
    try:
        import torch
        return {"torch": torch.__version__, "cuda": bool(torch.cuda.is_available()),
                "name": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None}
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}


def main() -> int:
    t0 = time.time()
    hp_raw = json.load(open(os.path.join(ML, "input/config/hyperparameters.json")))
    hp = {}
    for k, v in hp_raw.items():
        try:
            hp[k] = json.loads(v)
        except (TypeError, ValueError):
            hp[k] = v
    chans = channels(os.path.join(ML, "input/data"))
    ok_sha = {}
    for ch, want in (("base", hp.get("base_sha256")), ("dataset", hp.get("dataset_sha256")),
                     ("adapter", hp.get("adapter_sha256"))):
        if want:
            ok_sha[ch] = any(v["sha256"] == want for v in chans.get(ch, {}).values())
    net = network()
    from vlm import key as K
    probe_prompt = K.prompt("hand", {"task": "probe"}, ["top"])
    model = os.path.join(ML, "model")
    os.makedirs(os.path.join(model, "adapter"), exist_ok=True)
    weights = hashlib.sha256(b"jh-vlm probe adapter").digest() * 64
    with open(os.path.join(model, "adapter/adapter_model.safetensors"), "wb") as f:
        f.write(weights)
    with open(os.path.join(model, "adapter/adapter_config.json"), "w") as f:
        json.dump({"peft_type": "LORA", "probe": True}, f, sort_keys=True)
    metrics = {"probe": True, "hyperparameters": hp, "hyperparameters_all_strings": all(isinstance(v, str) for v in hp_raw.values()),
               "channels": chans, "channel_sha_ok": ok_sha, "network": net,
               "gpu": {"skipped": True} if os.environ.get("JH_PROBE_SKIP_NET") else gpu(),
               "prompt_sha256": hashlib.sha256(probe_prompt.encode()).hexdigest(), "python": sys.version.split()[0],
               "argv": sys.argv, "cwd": os.getcwd(), "wall_s": round(time.time() - t0, 3), "steps": 0, "loss": []}
    with open(os.path.join(model, "metrics.json"), "w") as f:
        json.dump(metrics, f, indent=1, sort_keys=True)
    with open(os.path.join(model, "evaluate.json"), "w") as f:
        json.dump({"probe": True, "n": 0, "questions": {}, "latency_ms": {"p50": None, "p95": None}}, f, indent=1)
    with open(os.path.join(model, "adapter.sha256"), "w") as f:
        for n in sorted(os.listdir(os.path.join(model, "adapter"))):
            f.write(f"{_sha(os.path.join(model, 'adapter', n))}  adapter/{n}\n")
    print(json.dumps({k: metrics[k] for k in ("channel_sha_ok", "network", "gpu", "hyperparameters_all_strings")}))
    return 0 if net["isolated"] is not False and all(ok_sha.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
