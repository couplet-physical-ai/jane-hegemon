"""era2-render step 2/5: our raw 640 px frames -> feed arm (imx = level 7 + imx678-v1; lin = + level 8) -> the public
recordings' AV1 encode -> 256 px log chain -> scripts/render_measure.py frame statistics, grouped by view and set."""
import json, sys, glob
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0, '.'); sys.path.insert(0, 'scripts'); sys.path.insert(0, '/data/jane-hegemon/scratch/era2-render/bin')
import render_measure as RM
from veil import camera3 as V3
from veil import camera as V1
import processR as PR
RAW = Path('/data/jane-hegemon/scratch/era2-render/probes/raw')
GROUPS = {"CTL": ["CTL"], "lit": "T913 T936 T982 T432 T436 T468 T471 T473 T476 T479 T486 T489 T590".split(),
          "dim": ["HELDOUT-GUARD-A"], "box": ["T458"], "nonbox_pass": ["HELDOUT-GUARD-B"]}   # held-out guard ids withheld
out = {}
sets = sys.argv[1].split(",") if len(sys.argv) > 1 else list(GROUPS)
for g in sets:
    for view in ("top", "wrist"):
        for arm in ("v1", "imx", "lin"):
            rows = []
            for t in GROUPS[g]:
                for f in sorted((RAW / t).glob(f"*/*_{view}*.png")):
                    a = np.asarray(Image.open(f).convert("RGB"))
                    idx = int(f.name.split("_")[0]); cam = PR.cam_of(f.name[:-4] + ".jpg")
                    x = V1.apply(a, cam, f"{t}|{f.parent.name}", idx) if arm == "v1" else \
                        V3.apply(PR.lin(a) if arm == "lin" else a, cam, f"{t}|{f.parent.name}", idx)
                    rows.append(RM.frame_stats(RM.log_chain(RM.av1(x))))
            if rows:
                s = RM.summarise(rows); s["name"] = f"ours-{arm}-{g}-{view}"
                out[s["name"]] = s
                print(json.dumps({"name": s["name"], "n": s["n"], **{k: round(s[k][0], 3) for k in ("shoulder", "Y5", "Y50", "Y95", "L50", "DR", "deep", "clip", "glints", "b1", "b3", "b5", "chroma_in", "mix")}}), flush=True)
Path(f"/data/jane-hegemon/scratch/era2-render/m3-{'_'.join(sets)}.json").write_text(json.dumps(out))
