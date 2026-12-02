#!/usr/bin/env python3
"""jh-l13-nightcap (B10): lineage 13's night-count recheck (DRY), built on lineage 12's recheck WITHOUT changing its model.

    JH_REPO=<checkout> l13recheck.py --exam <dry lineage-13 exam json> [--g 20000] [--g-bind 100000]
        [--weak-group arm|start] [--no-carry] [--draw '{"0": ["Txxx", "Tyyy"]}'] [--tag NAME]

Imports scratch/jh-l12-recheck/l12recheck.py (which imports its byte copy of lineage 11's recheck.py) and swaps only
its INPUTS, as l12recheck.py did for lineage 11's:
 1. Section 1 (D122 item 6, the night term): lineage 9's 8 + lineage 10's 8 + lineage 11's nights (as at lineage 12's
    freeze) + LINEAGE 12's nights. Lineage 12 scored every night library of an arm on the same dev cells in one eval
    file (runs/lineage-12/evals/g0-dev.json = the champion's 13 kept nights, g1-<candidate>-dev.json 14 nights,
    g1-<null>-dev.json 2 nights; each row carries metrics.night_ids / night_scores), so a lineage-12 night row is
    built from those per-night 0/1 scores over the cells valid in every night of the arm (R.kfo, the same K/F/O as
    the lineage 11 rows). The champion repeat (g1-champ-repeat: re-scores of stored libraries, not nights) and the
    guard evals are not read. Voided nights are absent from night_ids already (night-void events).
 2. Section 2 (the gate on the exam's shape): l12recheck's public-input shape, one boundary later: known = P4a + the
    plan's graduated + lineage 12's graduated + lineage 12's first-time DEV tasks (they graduate), capped per family at
    era2.targets (newest in, oldest out); first-time = the plan's joined + lineage 12's first_time_carry (unless
    --no-carry: whether the boundary rebuilds the carry is choice C10 / gate G-S6) + the ready pool, capped at the
    target; dev = n_f - 1 per family (or --draw: the dev tasks of one Vault draw). Per-scenario rates: lineage 12's
    champion g0-jane-harness-seed (= lineage 13's seed, Amendment 20) over its kept nights' dev rows; else the task's
    admission teacher record; else assumed (nominal 0.9, challenge 0.55).
 3. Section 3 (D125 item 4, resume_once W) on the shipped nights of lineages 9, 10, 11 and 12.
Read-only on every lineage file. Never reads final-*, heldout, sealed, vault. Writes only out/ here.
The DYNAMICS block is NOT in this model (no dynamics night, no dynamics part exists yet: B1-B8); see variance-plan.md.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics as st
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
L12DIR = Path('/data/jane-hegemon/scratch/jh-l12-recheck')
if not os.environ.get('JH_REPO'):
    raise SystemExit('set JH_REPO to a jane-hegemon checkout (its tasks/, scripts/era2.py and pack/exams/lineage-12.json are read)')
sys.path.insert(0, str(L12DIR))
# jh-l11-nights (nightsim.py, search.py: the model recheck.py imports) left scratch/ in a clean-up; byte copies restored
# read-only from s3://exowatt-jane-hegemon-archive/other/scratch/jh-l11-nights/ into deps/ (never into the old path)
sys.path.append(str(HERE / 'deps' / 'jh-l11-nights'))
import l12recheck as L12  # noqa: E402  (patches R.l10_nights -> l10 + l11 and R.exam_shape at import)

R = L12.R
REPO = L12.REPO
RUN12 = R.ROOT / 'runs/lineage-12'
CHAMP12 = 'g0-jane-harness-seed'   # lineage 12's retained champion = lineage 13's seed (runs/lineage-12/ended.json)
OPTS = {'draw': None}


def jl(p):
    with open(p) as f:
        return json.load(f)


def l12_start_libs():
    """{candidate: start library sha8} from the dream-started lines (every night of an arm starts from the gen's library)."""
    out = {}
    with open(RUN12 / 'events.jsonl') as f:
        for line in f:
            if '"dream-started"' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            out.setdefault(e.get('candidate'), (e.get('library_sha') or '?')[:8])
    return out


def l12_arm_files():
    """[(candidate id, eval file)] for the night evals (champion g0-dev + g1-<id>-dev); never champ-repeat / guard."""
    arms = [(CHAMP12, RUN12 / 'evals' / 'g0-dev.json')]
    for p in sorted((RUN12 / 'evals').glob('g1-g1-*-dev.json')):
        arms.append((p.name[len('g1-'):-len('-dev.json')], p))
    return arms


def l12_nights():
    out, missing, notes = [], [], []
    starts = l12_start_libs()
    for cid, p in l12_arm_files():
        if not p.exists():
            missing.append(str(p))
            continue
        rows = jl(p)
        part = {r['scenarioId']: r.get('part', 'known') for r in rows}
        ids = None
        cells = {}
        for r in rows:
            m = r.get('metrics') or {}
            ni, ns = list(m.get('night_ids') or []), list(m.get('night_scores') or [])
            if not r.get('valid') or len(ni) != len(ns):
                continue
            ids = ni if ids is None else ids
            if ni != ids:
                notes.append(f'{cid}: a row with other night ids {ni}: skipped')
                continue
            cells[(r['scenarioId'], int(r['rep']))] = ns
        if not ids or len(ids) < 2:
            notes.append(f'{cid}: {len(ids or [])} night(s): no within-arm spread, skipped')
            continue
        start = starts.get(cid, '?')
        for i, k in enumerate(ids):
            K, F, O, nk, nf = R.kfo({c: float(v[i]) for c, v in cells.items()}, part)
            out.append({'lineage': 12, 'arm': cid, 'night': k, 'K': K, 'F': F, 'O': O, 'cells': len(cells), 'nk': nk,
                        'nf': nf, 'rows': len(rows), 'valid_rows': len(cells),
                        'start': start if L12.OPTS['weak_group'] == 'start' else f'{start}/{cid}'})
        notes.append(f'{cid}: lineage 12 nights {ids} over {len(cells)} cells ({p.name})')
    return out, missing, notes


_l10_l11 = R.l10_nights


def l10_l11_l12(partial):
    n, missing, notes, xc, drafted, seen = _l10_l11(partial)
    n12, m12, notes12 = l12_nights()
    return n + n12, missing + m12, notes + notes12, xc, drafted, seen


R.l10_nights = l10_l11_l12


def champ_rates_l12():
    """{scenario: (successes, cells)} of lineage 12's champion over its kept nights (dev rows, every rep)."""
    acc = {}
    for r in jl(RUN12 / 'evals' / 'g0-dev.json'):
        m = r.get('metrics') or {}
        if not r.get('valid'):
            continue
        a = acc.setdefault(r['scenarioId'], [0, 0])
        for v in (m.get('night_scores') or []):
            a[0] += int(bool(v))
            a[1] += 1
    return acc


L12.champ_rates = champ_rates_l12   # exam_shape_l12 looks it up by name at call time


def exam_shape_l13(info, N=0):
    """l12recheck.exam_shape_l12 with the dev set of one Vault draw when --draw names it."""
    if OPTS['draw']:
        d = info['design']
        keep = {int(f): set(v) for f, v in OPTS['draw'].items()}
        d = dict(d, ft={f: ([t for t in ts if t in keep[f]] if f in keep else ts) for f, ts in d['ft'].items()})
        info = dict(info, design=d, ft_dev_n={f: (len(keep[f]) if f in keep else n) for f, n in info['ft_dev_n'].items()})
    return L12.exam_shape_l12(info, N)


R.exam_shape = exam_shape_l13


def build_design_l13(cand, e12, no_carry):
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from scripts import era2 as E2  # noqa: PLC0415
    orig = E2.used_ids
    E2.used_ids = lambda p, n: orig(p, 12)   # every task any lineage <= 12 named (l12recheck asks for <= 11)
    e = dict(e12)
    if no_carry:
        e['first_time_carry'] = {}
    try:
        return L12.build_design(cand, e, None)
    finally:
        E2.used_ids = orig


def load_candidate(path, no_carry):
    cand = jl(path)
    e12 = jl(REPO / 'pack/exams/lineage-12.json')
    design, notes = build_design_l13(cand, e12, no_carry)
    ft_dev_n = {f: max(0, len(v) - 1) for f, v in design['ft'].items()}
    info = {'path': str(path), 'given': str(path), 'kind': 'dry', 'design': design, 'ft_dev_n': ft_dev_n,
            'K_reps': int(((cand.get('dev_reps') or {}).get('default')) or 6),
            'R': int((cand.get('first_time') or {}).get('reps') or ((e12.get('first_time') or {}).get('reps')) or 2),
            'tol': (None, None), 'keys': {k: cand.get(k) for k in ('night_gate', 'night_counts', 'champion_repeat',
                                                                      'candidates_tested', 'regression_gate')},
            'ship_floor': (cand.get('night') or {}).get('ship_floor'), 'freeze_plan_shape': None, 'profiles': []}
    info['lean_reps'] = info['K_reps']
    return info, notes


def section3_l13(ship_floor):
    for p in (str(REPO), str(R.RESUME)):
        if p not in sys.path:
            sys.path.insert(0, p)
    import night_markers as NM  # noqa: PLC0415
    rows = {9: NM.nights(R.RUN9, None), 10: NM.nights(R.RUN10, None), 11: NM.nights(L12.RUN11, None),
            12: NM.nights(RUN12, None)}
    shipped = [(L, r) for L in rows for r in rows[L] if r.get('shipped')]
    wl = [int(r.get('last_w') or 0) - int(r.get('last_l') or 0) for _, r in shipped]
    by = {L: [int(r.get('last_w') or 0) - int(r.get('last_l') or 0) for LL, r in shipped if LL == L] for L in rows}
    med = st.median(wl) if wl else None
    W = max(int(ship_floor), int(math.floor(med / 2))) if wl else None
    return {'nights': {L: len(v) for L, v in rows.items()}, 'shipped': {L: len(v) for L, v in by.items()},
            'median_w_minus_l': med, 'median_by_lineage': {L: (st.median(v) if v else None) for L, v in by.items()},
            'ship_floor': ship_floor, 'W': W}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--exam', required=True)
    ap.add_argument('--g', type=int, default=20000)
    ap.add_argument('--g-bind', type=int, default=100000)
    ap.add_argument('--weak-group', choices=('start', 'arm'), default='arm',
                    help="weak-night group: 'arm' (default here: the basis of lineage 12's frozen sigma_n 0.023) or "
                         "'start' (D121 as pre-registered: the nights sharing a start library)")
    ap.add_argument('--no-carry', action='store_true', help="leave lineage 12's first_time_carry out (C10 / G-S6)")
    ap.add_argument('--draw', default=None, help='JSON {family: [dev tasks]}: the dev set of one Vault draw')
    ap.add_argument('--skip-s2', action='store_true')
    ap.add_argument('--tag', default='')
    a = ap.parse_args(argv)
    L12.OPTS['weak_group'] = a.weak_group
    L12.OPTS['drop_void_cand'] = False
    OPTS['draw'] = json.loads(a.draw) if a.draw else None
    t0 = time.time()
    info, dnotes = load_candidate(a.exam, a.no_carry)
    kr = info['K_reps']
    fl = math.sqrt(6 / kr)
    print(f'[{R.now()}] section 1 ...', file=sys.stderr, flush=True)
    s1rows = {'full': R.section1(True, a.g, 1.0, R.SIG_FLOOR)}
    binds = 'full'
    if kr < 6:
        s1rows = {'lean': R.section1(True, a.g, fl, R.SIG_FLOOR_LEAN), 'full': s1rows['full']}
        binds = 'lean'
    print(f'[{R.now()}] section 3 ...', file=sys.stderr, flush=True)
    s3 = section3_l13(int(info.get('ship_floor') or 2))
    s2 = None
    if not a.skip_s2:
        print(f'[{R.now()}] section 2 ...', file=sys.stderr, flush=True)
        s2 = R.section2(info, s1rows, binds, a.g, a.g_bind)
    out = {'argv': argv or sys.argv[1:], 'weak_group': a.weak_group, 'no_carry': a.no_carry, 'draw': OPTS['draw'],
           'design_notes': dnotes, 'design': {k: v for k, v in info['design'].items() if k != 'profiles'},
           'ft_dev_n': info['ft_dev_n'], 'K_reps': kr, 'R': info['R'], 'binds': binds,
           's1': {row: {k: v for k, v in s.items() if k not in ('nights', 'n9', 'n10', 'cases_sens')} for row, s in s1rows.items()},
           'nights': [{k: r.get(k) for k in ('lineage', 'arm', 'night', 'K', 'F', 'O', 'cells', 'weak', 'start', 'dev_arm')}
                      for r in s1rows[binds]['nights']],
           's3': {k: v for k, v in s3.items() if k != 'rows'}, 's2': None, 'run_s': round(time.time() - t0)}
    if s2:
        out['s2'] = {k: v for k, v in s2.items() if k not in ('forecast', 'grid_s1', 'grid_exam')}
        out['s2']['rows'] = {row: {k: v for k, v in r.items() if k in ('n', 'm', 'sigN_s1', 'sigN_exam', 'bind_steps', 'bind_power',
                                                                       'pess_N', 'pess_sig', 'decide', 'tolK', 'fl', 'dry_sens')}
                             for row, r in s2['rows'].items()}
    stamp = time.strftime('%Y%m%dT%H%MZ', time.gmtime())
    tag = (a.tag + '-' if a.tag else '') + ('nocarry-' if a.no_carry else '') + ('draw-' if a.draw else '') + f'weak{a.weak_group}-'
    (HERE / 'out').mkdir(exist_ok=True)
    p = HERE / 'out' / f'l13recheck-{tag}{stamp}.json'
    p.write_text(json.dumps(R.skeys(out), indent=1, default=str))
    print(L12.summary(out))
    print(f'wrote {p}', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
