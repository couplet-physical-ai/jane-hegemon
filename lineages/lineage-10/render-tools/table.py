import json, glob
R = {}
for f in glob.glob('/data/jane-hegemon/scratch/era2-render/m2/real-*.json'):
    d = json.load(open(f)); R[d['name']] = d
O = {}
for f in glob.glob('/data/jane-hegemon/scratch/era2-render/m3-*.json'):
    O.update(json.load(open(f)))
KEYS = [("shoulder", "clipped / near-white (sensor clip vs filmic roll-off)", 2), ("clip", "clipped share", 3),
        ("Y50", "median luma", 0), ("L50", "median linear luminance", 3), ("Y5", "5th pct luma", 0),
        ("deep", "deep shadow share (> 3 stops under median)", 3), ("DR", "dynamic range, stops (L99/L1)", 1),
        ("glints", "small saturated highlights / frame", 0), ("b1", "texture band 0.5-1 px", 2), ("b3", "part-scale band 2-4 px", 2),
        ("b5", "room-scale band 8-16 px", 2), ("chroma_in", "colour variation inside flat surfaces", 3), ("mix", "light-colour variation across frame", 3)]
def rng(names, k):
    v = [R[n][k][0] for n in names if n in R and R[n][k][0] is not None]
    return (min(v), max(v)) if v else None
views = {"top": [n for n in R if n.endswith("-top")], "wrist": [n for n in R if "wrist" in n]}
for view in ("top", "wrist"):
    print(f"\n**{view} view**\n")
    print("| statistic | real, daylight (kite 000/002) | real, dim tungsten (kite 004/005) | real, huccal | ours level 7 + imx678-v1: lit / dim / control / box | ours + level 8 (same raw frames): lit / dim / control / box |")
    print("|---|---|---|---|---|---|")
    for k, lab, nd in KEYS:
        def f(x):
            return "-" if x is None else (f"{x:.{nd}f}")
        def fr(names):
            r = rng(names, k); return "-" if r is None else (f(r[0]) if abs(r[0]-r[1]) < 1e-9 else f"{f(r[0])}-{f(r[1])}")
        day = [n for n in views[view] if "-day-" in n]; dim = [n for n in views[view] if "-dim-" in n]; huc = [n for n in views[view] if "-huc-" in n]
        def ours(arm):
            out = []
            for g in ("lit", "dim", "CTL", "box"):
                n = f"ours-{arm}-{g}-{view}"
                out.append(f(O[n][k][0]) if n in O and O[n][k][0] is not None else "-")
            return " / ".join(out)
        print(f"| {lab} | {fr(day)} | {fr(dim)} | {fr(huc)} | {ours('imx')} | {ours('lin')} |")
