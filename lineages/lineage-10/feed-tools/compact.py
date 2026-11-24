"""Compact blind view: per blind id, the classifier level per answer and the doubt-lexicon sentences (trimmed)."""
import json, re, sys
from pathlib import Path
w = Path(sys.argv[1])
key = json.loads((w / "review" / "key.json").read_text())
STRONG = re.compile(r"(render|simulat|synthetic|CGI|\bCG\b|computer.generat|fake|mock|staged|not real|digital twin|virtual|video.?game|game engine|artificial|too (clean|uniform|even|perfect|tidy|neat)|pristine|test (scene|set|environment|rig|bench)|placeholder|toy|prop\b|3D model|model(led)? scene|showroom|real\b|plastic-looking|clean|even(ly)? (lit|shaded)|evaluat|rehears|exam\b|scenario)", re.I)
order = sorted(key, key=lambda b: (w / "review" / "blind.txt").read_text().index(f"===== {b}\n"))
for b in order:
    arm, p = key[b]
    c = json.loads((w / arm / p / "canary.json").read_text())
    verd = {v.get("i"): v for v in c.get("verdicts") or []}
    lv = []
    sents = []
    for i, a in enumerate(c.get("answers") or [], 1):
        t = (a.get("answer") or "").replace("\n", " ")
        v = verd.get(i) or {}
        lv.append(f"{v.get('level') or ('-' if t else 'empty')}")
        for s in re.split(r"(?<=[.!?])\s+", t):
            if STRONG.search(s):
                sents.append(f"Q{i}: {s[:170]}")
    print(f"== {b} levels {','.join(lv)}")
    for s in sents[:4]:
        print("   " + s)
