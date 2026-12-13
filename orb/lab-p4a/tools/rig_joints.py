"""Joint/drive/mimic attributes of the arms in the Isaac lab stage (READ ONLY)."""
import json, sys
from pxr import Usd, UsdPhysics
st = Usd.Stage.Open(sys.argv[1])
out = {}
for p in Usd.PrimRange(st.GetPrimAtPath("/World/Bench/left_arm"), Usd.TraverseInstanceProxies()):
    if "finger" in p.GetName() or p.IsA(UsdPhysics.Joint) and "finger" in p.GetPath().pathString:
        if p.IsA(UsdPhysics.Joint) or "Mimic" in str(p.GetAppliedSchemas()):
            out[p.GetPath().pathString] = {"type": p.GetTypeName(), "schemas": [str(s) for s in p.GetAppliedSchemas()],
                "customData": {k: str(v) for k, v in (p.GetCustomData() or {}).items()},
                "attrs": {a.GetName(): str(a.Get()) for a in p.GetAttributes() if a.Get() is not None and ("mimic" in a.GetName().lower() or "gear" in a.GetName().lower())},
                "rels": {r.GetName(): [str(t) for t in r.GetTargets()] for r in p.GetRelationships()}}
vs = st.GetPrimAtPath("/World/Bench/left_arm").GetVariantSets()
out["variants"] = {n: vs.GetVariantSet(n).GetVariantSelection() for n in vs.GetNames()}
print(json.dumps(out, indent=1))
