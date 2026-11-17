#!/usr/bin/env bash
# Hourly (cron): keep the lineage's boxes alive while a lineage or real smoke runs, sweep idle ones when none does.
#   - a jane-lineage-* / jane-smoke-* user unit is active -> `fleet extend --campaign jh-l1 --hours 4` (shutoff tags stay
#     fresh for runs over 12 h; a dead orchestrator lets the boxes auto-off within 4 h)
#   - none active -> `fleet idle-sweep` (stops our boxes idle >= 15 min; never other tenants' work)
# Nights leave boxes idle for up to ~2 h, so idle-sweep never runs while a lineage is active.
set -uo pipefail
cd "$(dirname "$0")/.."
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export PATH=/usr/local/bin:/usr/bin:/bin:$HOME/.local/bin:$PATH
export AWS_PROFILE=${AWS_PROFILE:-exowatt-sso} AWS_PAGER= GIT_TERMINAL_PROMPT=0
CAMP=${JH_LANE_CAMPAIGNS:-jh-l1}
active=$(timeout 10 systemctl --user list-units --state=active --no-legend 'jane-lineage-*' 'jane-smoke-*' 2>/dev/null | awk '{print $1}' | tr '\n' ' ')
echo "[$(date -u +%FT%TZ)] active: ${active:-none}"
if [ -n "$active" ]; then
  for c in ${CAMP//,/ }; do timeout 600 python3 -m fleet extend --campaign "$c" --hours 4 2>&1 | tail -2; done
else
  timeout 900 python3 -m fleet idle-sweep 2>&1 | tail -12
fi
