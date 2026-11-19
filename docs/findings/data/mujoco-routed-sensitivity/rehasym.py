"""L2 rehearsals (all Isaac), D33 train cells: is the new-vs-old loss asymmetry a library effect or the cached baseline's luck?
Per cell: the old (cached base) row, and every distinct new-library Isaac row; plus the base library's own repeat rows
(L3 D34 repeats are not in L2; instead use the base library rows in rehearsals where the 'new' library == base, if any)."""
import json, glob, hashlib
from collections import defaultdict
D33 = {"nominal", "v1:different_ball", "v1:distractors_near", "v1:friction_low", "v1:nudge_boat", "v2:missing_object", "v2:stall_long", "v2:stall_short"}
def cond(s): return s.split('/')[1]
old = {}; new = defaultdict(list); seen = set(); W = L = 0; nlab = 0
for f in sorted(glob.glob('/data/jane-hegemon/runs/lineage-2/rounds/*/night/rehearsals/rehearsal-*.json')):
    d = json.load(open(f))
    o = {(r['scenario'], r['seed']): r for r in d['rows']['old']}
    for r in d['rows']['new']:
        k = (r['scenario'], r['seed'])
        if cond(k[0]) not in D33 or not r.get('valid') or k not in o or not o[k].get('valid'): continue
        rid = (k, r.get('box_id'), r.get('wall_s'))
        ob = o[k]; old[k] = (ob.get('box_id'), ob.get('wall_s'), bool(ob['success']))
        if rid in seen: continue
        seen.add(rid); new[k].append(bool(r['success']))
        nlab += 1; W += (r['success'] and not ob['success']); L += (ob['success'] and not r['success'])
olds = {k: v[2] for k, v in old.items()}
print('distinct old rows per cell (should be 1):', len({(k, v[0], v[1]) for k, v in old.items()}) , 'cells', len(old))
n_new = sum(len(v) for v in new.values()); s_new = sum(sum(v) for v in new.values())
print(f'new rows {n_new}, success {s_new/n_new:.4f}; old rows {len(olds)} success {sum(olds.values())/len(olds):.4f}; W {W} L {L} of {nlab}')
# expected W-L under 'no library effect' given new-row success rate p_c per cell = pooled new success in that cell:
# with old fixed at its realized outcome, E[W-L] = sum_new (p_new_cell - old_cell)
loss_cells = {k: (olds[k], sum(not x for x in v), len(v)) for k, v in new.items() if olds[k] and any(not x for x in v)}
win_cells = {k: (olds[k], sum(v), len(v)) for k, v in new.items() if not olds[k]}
print('cells where old succeeded and some new failed:', len(loss_cells), sorted(loss_cells.items(), key=lambda x: -x[1][1])[:10])
print('cells where old failed:', win_cells)
# base-rate check: new-library success over all D33 train cells vs old realized
per_cond = defaultdict(lambda: [0, 0, 0, 0])
for k, v in new.items():
    c = cond(k[0]); per_cond[c][0] += sum(v); per_cond[c][1] += len(v); per_cond[c][2] += olds[k]; per_cond[c][3] += 1
for c, (a, b, x, y) in sorted(per_cond.items()):
    print(f'{c}: new {a}/{b}={a/b:.3f}  old {x}/{y}={x/y:.3f}')
json.dump({'W': W, 'L': L, 'labels': nlab, 'new_succ': s_new / n_new, 'old_succ': sum(olds.values()) / len(olds),
           'cells': len(olds), 'loss_cells': len(loss_cells), 'per_cond': per_cond}, open('rehasym.json', 'w'), indent=1)
