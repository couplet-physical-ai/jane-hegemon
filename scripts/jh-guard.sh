#!/usr/bin/env bash
# jh-guard: a small always-on user service (scripts/systemd/jh-guard.service), two jobs.
#
# 1. earlyoom protection for running lineages. The devbox runs earlyoom (SIGTERM at <= 10 % MemAvailable, no swap).
#    On Nov 17 20:21Z a brief memory spike made it SIGTERM 18 of farce's processes in badness order, among them
#    lineage 2's three round processes (the core exited). Every minute this lowers oom_score_adj to -500 on every
#    process of every active jane-lineage-* unit (the core, its rounds, Jane's nights, lane ssh), so earlyoom and the
#    kernel pick other victims first. Children inherit the value, so this mostly touches each new unit once.
#    (A lineage killed anyway is resumed by the driver, D35 + hegemon#12; this only makes it rarer.)
# 2. memory watch. Every 10 s it reads MemAvailable. Below 25 % it appends a snapshot (free, top RSS processes, the
#    largest user cgroups) to /data/jane-hegemon/mem/<date>.log, at most once a minute, so the next spike has a name.
set -u
LOG_DIR=${JH_MEM_DIR:-/data/jane-hegemon/mem}
LOW_PCT=${JH_MEM_LOW_PCT:-25}
ADJ=${JH_OOM_ADJ:--500}
mkdir -p "$LOG_DIR"
UCG=/sys/fs/cgroup/user.slice/user-$(id -u).slice/user@$(id -u).service

protect() {
  local u cg p a
  for u in $(timeout 10 systemctl --user list-units --type=service --state=active --no-legend --plain 'jane-lineage*' \
             2>/dev/null | awk '{print $1}'); do
    cg=$(timeout 10 systemctl --user show -p ControlGroup --value "$u" 2>/dev/null)
    [ -n "$cg" ] && [ -r "/sys/fs/cgroup$cg/cgroup.procs" ] || continue
    while read -r p; do
      [[ "$p" =~ ^[0-9]+$ ]] && [ "$p" -gt 1 ] || continue
      a=$(cat "/proc/$p/oom_score_adj" 2>/dev/null) || continue
      if [ "$a" -gt "$ADJ" ]; then
        timeout 10 sudo -n choom -n "$ADJ" -p "$p" >/dev/null 2>&1 \
          && echo "$(date -u +%FT%TZ) protect $u pid $p oom_score_adj $a -> $ADJ" >> "$LOG_DIR/protect.log"
      fi
    done < "/sys/fs/cgroup$cg/cgroup.procs"
  done
}

snapshot() {
  local pct=$1 f="$LOG_DIR/$(date -u +%F).log" d
  {
    echo "== $(date -u +%FT%TZ) MemAvailable ${pct}%"
    free -m
    echo "-- top RSS"
    ps -eo rss,pid,user,etimes,args --sort=-rss | head -20 | cut -c1-220
    echo "-- largest user cgroups (memory.current MiB)"
    for d in "$UCG"/*.slice/*/ "$UCG"/*.slice/ /sys/fs/cgroup/user.slice/user-*.slice/session-*.scope/ /sys/fs/cgroup/system.slice/*/; do
      [ -r "$d/memory.current" ] && echo "$(( $(cat "$d/memory.current") / 1048576 )) ${d#/sys/fs/cgroup/}"
    done | sort -n | tail -20
  } >> "$f" 2>&1
}

last_snap=0; last_protect=0
while true; do
  now=$(date +%s)
  if [ $((now - last_protect)) -ge 60 ]; then protect; last_protect=$now; fi
  pct=$(awk '/^MemTotal:/{t=$2} /^MemAvailable:/{a=$2} END{if (t) printf "%d", a*100/t}' /proc/meminfo)
  if [ -n "$pct" ] && [ "$pct" -lt "$LOW_PCT" ] && [ $((now - last_snap)) -ge 60 ]; then snapshot "$pct"; last_snap=$now; fi
  sleep 10
done
