#!/usr/bin/env python3
"""Torch-free inspector for PyTorch zip checkpoints: prints every tensor key, shape, dtype.
Usage: ptinspect.py FILE.pt [--json]"""
import json, pickle, sys, zipfile, hashlib

class _Stor:
    def __init__(self, dtype, key, numel):
        self.dtype, self.key, self.numel = dtype, key, numel

class _T:
    def __init__(self, stor, offset, size, stride):
        self.stor, self.offset, self.size, self.stride = stor, offset, tuple(size), tuple(stride)

def _rebuild_tensor_v2(stor, offset, size, stride, *a, **k):
    return _T(stor, offset, size, stride)

def _rebuild_parameter(t, *a, **k):
    return t

class _Dtype:
    def __init__(self, name): self.name = name

class _OD(dict):
    def __setstate__(self, st):
        self._state = st

class _Obj(dict):
    def __init__(self, *a, **k):
        super().__init__(); self["__args__"] = a
    def __setstate__(self, st):
        if isinstance(st, dict): self.update(st)
        else: self["__state__"] = st

class U(pickle.Unpickler):
    def find_class(self, mod, name):
        if name == "_rebuild_tensor_v2": return _rebuild_tensor_v2
        if name == "_rebuild_parameter": return _rebuild_parameter
        if mod == "collections" and name == "OrderedDict": return _OD
        if mod.startswith("torch") and name.endswith("Storage"): return _Dtype(name)
        if mod == "torch" and name in ("float32", "float64", "int64", "bfloat16", "float16"): return _Dtype(name)
        try:
            return super().find_class(mod, name)
        except Exception:
            return type(name, (_Obj,), {})
    def persistent_load(self, pid):
        # ('storage', storage_type, key, location, numel)
        _, st, key, _loc, numel = pid
        return _Stor(getattr(st, "name", str(st)), key, numel)

def load(path):
    z = zipfile.ZipFile(path)
    pk = [n for n in z.namelist() if n.endswith("data.pkl")][0]
    obj = U(z.open(pk)).load()
    return obj

def walk(o, p="", out=None):
    out = [] if out is None else out
    if isinstance(o, _T):
        n = 1
        for s in o.size: n *= s
        out.append({"key": p, "shape": list(o.size), "dtype": o.stor.dtype, "numel": n})
    elif isinstance(o, dict):
        for k, v in o.items(): walk(v, f"{p}.{k}" if p else str(k), out)
    elif isinstance(o, (list, tuple)):
        for i, v in enumerate(o): walk(v, f"{p}[{i}]", out)
    return out

def meta(o, p="", out=None):
    out = {} if out is None else out
    if isinstance(o, dict):
        for k, v in o.items():
            if isinstance(v, (int, float, str, bool)) or v is None: out[f"{p}.{k}" if p else str(k)] = v
            elif isinstance(v, (list, tuple)) and all(isinstance(x, (int, float, str)) for x in v) and len(v) < 40:
                out[f"{p}.{k}" if p else str(k)] = list(v)
            elif isinstance(v, dict): meta(v, f"{p}.{k}" if p else str(k), out)
    return out

if __name__ == "__main__":
    f = sys.argv[1]
    o = load(f)
    ts = walk(o)
    r = {"file": f, "sha256": hashlib.sha256(open(f, "rb").read()).hexdigest(), "tensors": ts,
         "numel_total": sum(t["numel"] for t in ts), "meta": meta(o)}
    print(json.dumps(r, indent=1))


def arrays(path):
    """Return {key: numpy array} for every tensor (float32/float64 storages, contiguous)."""
    import numpy as np
    z = zipfile.ZipFile(path)
    names = z.namelist()
    root = [n for n in names if n.endswith("data.pkl")][0].rsplit("/", 1)[0]
    o = U(z.open(root + "/data.pkl")).load()
    dt = {"FloatStorage": np.float32, "DoubleStorage": np.float64, "LongStorage": np.int64}
    out = {}
    def rec(x, p):
        if isinstance(x, _T):
            raw = np.frombuffer(z.read(f"{root}/data/{x.stor.key}"), dtype=dt[x.stor.dtype])
            n = 1
            for s in x.size: n *= s
            out[p] = raw[x.offset:x.offset + n].reshape(x.size).copy()
        elif isinstance(x, dict):
            for k, v in x.items(): rec(v, f"{p}.{k}" if p else str(k))
    rec(o, "")
    return out, o
