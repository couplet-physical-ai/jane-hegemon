#!/usr/bin/env bash
# Hourly (cron): keep the lineage's boxes alive while a lineage or real smoke runs, sweep idle ones when none does.
#   - a jane-lineage-* / jane-smoke-* user unit is active -> `fleet extend --campaign jh-l1 --hours 4` (shutoff tags stay
#     fresh for runs over 12 h; a dead orchestrator lets the boxes auto-off within 4 h)
#   - none active -> `fleet idle-sweep` (stops our boxes idle >= 15 min; never other tenants' work)
# Nights leave boxes idle for up to ~2 h, so idle-sweep never runs while a lineage is active.
#   - always: `fleet idle-sweep --campaign jh-mj` (the MuJoCo CPU boxes, D33): a CPU box comes back in ~2 min
#     (stage/mjlanes.py brings one up when MuJoCo cells wait and mj-autoscale.json allows it), so it never idles
#     through a night
set -uo pipefail
cd "$(dirname "$0")/.."
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export PATH=/usr/local/bin:/usr/bin:/bin:$HOME/.local/bin:$PATH
export AWS_PROFILE=${AWS_PROFILE:-exowatt-sso} AWS_PAGER= GIT_TERMINAL_PROMPT=0
CAMP=${JH_LANE_CAMPAIGNS:-jh-l1}
MJ=${JH_MJ_LANE_CAMPAIGNS:-jh-mj}
# remote nights (docs/operations/remote-nights.md): the night boxes live while a lineage does (none: nothing to do)
NIGHT=${JH_NIGHT_CAMPAIGNS:-jh-night}
# jane-lineages.service is the always-on lineage driver: while it runs a lineage is in progress or about to start (a
# lineage unit can be down for minutes between restarts; the 18:17Z Nov 18 tick idle-swept two lane boxes in such a gap)
active=$(timeout 10 systemctl --user list-units --state=active --no-legend 'jane-lineage-*' 'jane-lineages.service' 'jane-smoke-*' 2>/dev/null | awk '{print $1}' | tr '\n' ' ')
echo "[$(date -u +%FT%TZ)] active: ${active:-none}"
# One dated line per run for the extension (jh-trace-lines, Nov 25; the `tail -2` of the JSON kept only `]` `}`):
#   [ISO] fleet-tick: extended N boxes to HH:MMZ (earliest shutoff now HH:MMZ) ...
EXT=$(mktemp -d "${TMPDIR:-/tmp}/fleet-tick.XXXXXX")
trap 'rm -rf "$EXT"' EXIT
extend() {   # $1 campaign: fleet extend +4 h, its output kept for the summary line
  timeout 600 python3 -m fleet extend --campaign "$1" --hours 4 > "$EXT/$1.out" 2>&1
  echo $? > "$EXT/$1.rc"
}
summary() {
  timeout 60 python3 - "$EXT" ${CAMP//,/ } ${NIGHT//,/ } ${MJ//,/ } <<'PY'
import json, sys, time
from pathlib import Path
from fleet import state
d, camps = Path(sys.argv[1]), sys.argv[2:]
hm = lambda t: time.strftime("%H:%MZ", time.gmtime(t)) if t else "--:--Z"
res, bad = [], []
for c in camps:
    out = (d / f"{c}.out").read_text() if (d / f"{c}.out").exists() else ""
    rc = (d / f"{c}.rc").read_text().strip() if (d / f"{c}.rc").exists() else "?"
    try:
        res += json.loads(out[out.index("\n{") + 1 if not out.startswith("{") else 0:])["results"]
    except (ValueError, KeyError):
        pass
    if rc != "0":
        bad.append(f"{c} rc {rc}: {' '.join(out.split())[-120:]}")
st = state.load()
dl = [r.get("shutoff_at") for r in (st.get("boxes") or {}).values() if r.get("campaign") in camps
      and r.get("active", True) and r.get("state") == "running" and r.get("shutoff_at")]
to = max((r["shutoff_at"] for r in res if r.get("shutoff_at")), default=None)
unver = sum(1 for r in res if r.get("verified") is False)
print(f"[{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}] fleet-tick: extended {len(res)} boxes to {hm(to)} "
      f"(earliest shutoff now {hm(min(dl) if dl else None)}) of {len(dl)} running in {','.join(camps)}"
      + (f"; autooff not verified on {unver}" if unver else "") + (f"; FAILED {'; '.join(bad)}" if bad else ""))
PY
}
if [ -n "$active" ]; then
  for c in ${CAMP//,/ }; do extend "$c"; done
  for c in ${NIGHT//,/ }; do extend "$c"; done
  for c in ${MJ//,/ }; do
    timeout 900 python3 -m fleet idle-sweep --campaign "$c" 2>&1 | tail -4
    extend "$c"   # the busy ones keep running
  done
  summary
else
  timeout 900 python3 -m fleet idle-sweep 2>&1 | tail -12
fi
