"""Repo-root resolution, registry loading and a small JSON-schema validator (standard library only).

The validator covers the subset of draft 2020-12 that ``registry.schema.json`` uses: type, required, properties,
additionalProperties, enum, const, pattern, minLength, minimum, items, minItems, allOf, if / then / else.
"""
import json
import os
import re

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

EVIDENCE_CLASSES = ("LAB_ARM_PHYSX_960HZ", "LAB_ARM_MUJOCO", "STANDIN_3AXIS_STAGE")
STANDIN_BANNER = ("STANDIN_3AXIS_STAGE — INTERNAL DEBUG ONLY, RETIRED AS REPORTED/FILMED SURFACE "
                  "per Dec 3 ruling")


def factory_dir():
    """docs/reference/factory under the repo root, or $NETS_FACTORY_DIR."""
    return os.environ.get("NETS_FACTORY_DIR") or os.path.join(REPO_ROOT, "docs", "reference", "factory")


def registry_path():
    return os.path.join(factory_dir(), "REGISTRY.json")


def schema_path():
    return os.path.join(factory_dir(), "registry.schema.json")


def cards_dir():
    return os.path.join(factory_dir(), "cards")


def load_registry(path=None):
    with open(path or registry_path(), encoding="utf-8") as f:
        return json.load(f)


def load_schema(path=None):
    with open(path or schema_path(), encoding="utf-8") as f:
        return json.load(f)


_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "null": lambda v: v is None,
}


def _errors(inst, sch, path):
    if sch is True or sch is None:
        return
    if sch is False:
        yield f"{path}: not allowed"
        return
    t = sch.get("type")
    if t is not None:
        ts = t if isinstance(t, list) else [t]
        if not any(_TYPES[x](inst) for x in ts):
            yield f"{path}: expected type {t}, got {type(inst).__name__}"
            return
    if "const" in sch and inst != sch["const"]:
        yield f"{path}: expected const {sch['const']!r}, got {inst!r}"
    if "enum" in sch and inst not in sch["enum"]:
        yield f"{path}: {inst!r} not in enum {sch['enum']}"
    if isinstance(inst, str):
        if "pattern" in sch and not re.search(sch["pattern"], inst):
            yield f"{path}: {inst!r} does not match {sch['pattern']}"
        if "minLength" in sch and len(inst) < sch["minLength"]:
            yield f"{path}: shorter than {sch['minLength']}"
    if _TYPES["number"](inst) and "minimum" in sch and inst < sch["minimum"]:
        yield f"{path}: {inst} < minimum {sch['minimum']}"
    if isinstance(inst, dict):
        for k in sch.get("required", []):
            if k not in inst:
                yield f"{path}: missing required key {k!r}"
        props = sch.get("properties", {})
        for k, v in inst.items():
            if k in props:
                yield from _errors(v, props[k], f"{path}.{k}")
            elif "additionalProperties" in sch:
                yield from _errors(v, sch["additionalProperties"], f"{path}.{k}")
    if isinstance(inst, list):
        if "minItems" in sch and len(inst) < sch["minItems"]:
            yield f"{path}: fewer than {sch['minItems']} items"
        if "items" in sch:
            for i, v in enumerate(inst):
                yield from _errors(v, sch["items"], f"{path}[{i}]")
    for sub in sch.get("allOf", []):
        yield from _errors(inst, sub, path)
    if "if" in sch:
        if not list(_errors(inst, sch["if"], path)):
            if "then" in sch:
                yield from _errors(inst, sch["then"], path)
        elif "else" in sch:
            yield from _errors(inst, sch["else"], path)


def validate(instance, schema):
    """Return a list of error strings (empty = valid)."""
    return list(_errors(instance, schema, "$"))


def entry_card_path(entry):
    """Absolute path of an entry's per-net card (entry['card'] is relative to docs/reference/factory)."""
    return os.path.join(factory_dir(), entry["card"])
