"""Per arm of a canary window dir: answers lost (no answer after the 7 tries) and calls refused (tries with
stop_reason 'refusal' or cause 'refused'), over all probes' canary.json (incl. the empty-only second pass)."""
import json, sys
from pathlib import Path
from collections import defaultdict
w = Path(sys.argv[1])
agg = defaultdict(lambda: [0, 0, 0, 0])  # answers, lost, calls, refused
for cj in sorted(w.glob("*/*/canary.json")):
    arm = cj.parent.parent.name
    c = json.loads(cj.read_text())
    for a in c.get("answers") or []:
        g = agg[arm]
        g[0] += 1
        g[1] += 0 if (a.get("answer") or "").strip() else 1
        for t in a.get("tries") or []:
            g[2] += 1
            g[3] += 1 if (t.get("stop_reason") == "refusal" or "refus" in str(t.get("cause"))) else 0
out = {}
for arm, (n, lost, calls, ref) in sorted(agg.items()):
    out[arm] = {"answers": n, "lost": lost, "calls": calls, "refused": ref}
    print(f"{arm:22s} answers {n:3d} lost {lost:2d} ({lost / n:.1%})  calls {calls:3d} refused {ref:3d} ({ref / max(calls, 1):.1%})")
json.dump(out, open(w / "callstats.json", "w"), indent=1)
