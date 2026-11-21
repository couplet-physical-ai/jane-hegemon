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
if [ -n "$active" ]; then
  for c in ${CAMP//,/ }; do timeout 600 python3 -m fleet extend --campaign "$c" --hours 4 2>&1 | tail -2; done
  for c in ${NIGHT//,/ }; do timeout 600 python3 -m fleet extend --campaign "$c" --hours 4 2>&1 | tail -2; done
  for c in ${MJ//,/ }; do
    timeout 900 python3 -m fleet idle-sweep --campaign "$c" 2>&1 | tail -4
    timeout 600 python3 -m fleet extend --campaign "$c" --hours 4 2>&1 | tail -2   # the busy ones keep running
  done
else
  timeout 900 python3 -m fleet idle-sweep 2>&1 | tail -12
fi
