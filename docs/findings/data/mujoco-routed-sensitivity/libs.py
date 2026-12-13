import json, hashlib
from pathlib import Path
def files_sha(d):
    d=Path(d); h=hashlib.sha256()
    for p in sorted(x for x in d.rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        h.update(str(p.relative_to(d)).encode()+b"\0"+p.read_bytes()+b"\0")
    return h.hexdigest()[:8]
R=Path('/data/jane-hegemon/runs')
out={}
for L in (2,3):
    for rd in sorted((R/f'lineage-{L}/rounds').iterdir()):
        if rd.name.endswith('.n1'): continue
        rj=rd/'round.json'
        if not rj.exists(): continue
        s=json.loads(rj.read_text())
        libs=s.get('library_outs') or ([s['library_out']] if s.get('library_out') else [])
        shas=[files_sha(l) if Path(l).exists() else None for l in libs]
        nights=[n.get('shipped') for n in s.get('nights') or []]
        reh=[ (n.get('rehearsal') or {}) for n in s.get('nights') or []]
        out[f'L{L}/{rd.name}']={'lib_in':s.get('library_in'),'lib_in_sha':files_sha(s['library_in']) if s.get('library_in') and Path(s['library_in']).exists() else None,'shas':shas,'shipped':nights,'reh':[(r.get('wins'),r.get('losses'),r.get('orders')) for r in reh],'no_change':bool(s.get('no_change')),'done':s.get('done'),'arms':sorted(p.stem for p in (rd/'arms').glob('*.json') if not p.stem.startswith('rehearse'))}
        print(f'L{L}/{rd.name}', out[f'L{L}/{rd.name}']['lib_in_sha'], shas, nights, out[f'L{L}/{rd.name}']['reh'], 'NC' if s.get('no_change') else '')
json.dump(out,open('libs.json','w'),indent=1)
