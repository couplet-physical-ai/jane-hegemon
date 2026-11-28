#!/usr/bin/env python3
"""Era-2 lane bookings on shared GPU boxes (overseer ruling, Nov 23 2026): a booking may never take a box past its
capacity, and a guest run checks the host's lab tree before it starts. Stdlib only; runs on the devbox.

    python3 scripts/era2_box.py list
    python3 scripts/era2_box.py book --worker W --box i-... --lanes N [--weight 2] [--port0 P] [--minutes M]
                                     [--final] [--lab-commit SHA | --task TID] [--purpose TEXT]
    python3 scripts/era2_box.py labcheck --box i-... (--lab-commit SHA | --task TID)
    python3 scripts/era2_box.py release (--id B | --worker W --box i-...)
    python3 scripts/era2_box.py extend --id B --minutes M [--worker W]
    python3 scripts/era2_box.py book ... --hold-unit U | --hold-pid P [--hold-ledger TAG]   (held while its job runs)
    python3 scripts/era2_box.py run --worker W --box i-... --lanes N [book flags] -- CMD ...
        CMD may use {box} {port0} {lanes} {ports} (or $ERA2_BOX $ERA2_PORT0 $ERA2_LANES, substituted literally too);
        the booking is released when CMD ends (any exit, SIGINT/SIGTERM/SIGHUP forwarded to CMD first).

State: /data/jane-hegemon/era2/bookings.json (ERA2_DIR overrides the dir), read-modify-write under flock on
bookings.json.lock, atomic write (tmp + rename). Expired bookings are dropped on every call. A booking made by `run`
records the wrapper's pid (+ its start time): it stays while that process lives (at most HARD_S past its start), so a
long check never loses its lanes; a killed wrapper's booking ends at its expiry.

Held bookings (jh-booking-renew, Nov 24): a booking may be held for as long as its job runs, at most HARD_S (12 h)
after its start:
- `book ... --hold-unit U` (a systemd user unit on this devbox) or `--hold-pid P` (a live pid here): every bookings
  call renews it to now + 120 min while U is active / P lives; a unit that has not started yet holds it too (the
  operator books before the job's unit exists: the reference arm, BOUNDARY.md); once U or P is gone it ends 10 min
  later. A `run` booking (its wrapper's pid) is renewed the same way while the wrapper lives.
- `extend --id B --minutes M --worker W` (the holder's name): renews past start + 120 min, each time at most 120 min
  ahead, never past start + 12 h. Without --worker, extend is as before (at most start + 120 min).
- A plain `book --minutes N` is as before: it ends at its expiry.
Overrun: before a lapsed booking (past its expiry, or past 12 h) is dropped, the cheapest local evidence that its
lanes still run is read: its holder pid/unit alive, or a lane in the fleet ledger (FLEET_DIR/stage-lanes.json) on its
box whose runner lives on this host and that is the holder's (tag == --hold-ledger, e.g. a rehearsal's --out or the
arm's work dir; runner in the holder unit's cgroup or the holder pid; or a lane on the booking's ports). Then it is
kept, marked `overrun` (re-checked on every call), printed by `list`, and its slots stay taken (book refuses them).
The stored `expiry` of a held or overrun booking is rolled forward, so older copies of this script (worktrees) keep it
too (they still drop anything older than their own 6 h cap). FINAL bookings keep every protection they had.

Rules (book refuses with exit 2 and one line):
- era2 boxes only: fleet status campaign `jh-era2-*` (never jh-l1, jh-night, jh-mj, jh-parity), state running + ready;
- capacity = the box's `lanes` in fleet status (6 on a g7.8xlarge, 8 on a pool g6e.8xlarge); a booking takes
  lanes x weight slots (weight 2 = particle/deformable lane, stage/laneweight.py); at most 3 weight-2 lanes per box;
- port ranges [port0, port0 + ports) never overlap on one box; without --port0 a free range from 9000 up is handed out
  (one port per lane: learning.eval.batch uses port0 + i). Auto ranges skip 8790-8999: the kit/validate/reference
  defaults (8790, 8810, 8860) and stage.lanes' own runner range 8900-8999 that an owner's lanes use unbooked;
- --final (an admission record for task.json) only on the scoring class, a US g7.8xlarge; a final that does not fit
  because of non-final bookings names them (finals have priority: ask them to yield; nothing is evicted);
- one worker holds at most 4 lanes per box at a time (finals included) unless nobody else has a booking there.

Lab pin: the box's lab tree is not a git checkout: stage.box.prepare rsyncs a `git archive` of physical-ai-lab to
~/jh/lab/<commit>/ and writes ~/jh/READY.json, whose `lab_commit` is the tree tasks.validate / tasks.reference run
(Boxed.commit). labcheck reads READY.json and that tree's .jh-snapshot.json (`repo_commit`) over the fleet's ssh
(fleet.health.ssh_argv: BatchMode, pinned host key, bounded 30 s), then asks the devbox's read-only lab repo
(~/src/physical-ai-lab, JH_LAB_SRC) `git merge-base --is-ancestor NEED HOST`. Not an ancestor, or an object the repo
lacks = FAIL: the guest must not start; the box owner runs `python3 -m stage prepare --box ID --lab-commit <sha>`.

It never starts, stops or tags a box and makes no AWS call. When status.json is older than STALE_S it runs
`python3 -m fleet status --no-quota` once (bounded; serialized by a flock here; the fleet writes state under its own
flock and status.json by atomic rename, so it is safe beside the */5 cron tick).
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import secrets
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ERA2_PREFIX = "jh-era2-"
NEVER = ("jh-l1", "jh-night", "jh-mj", "jh-parity")
TYPE_LANES = {"g7.8xlarge": 6, "g6e.8xlarge": 8, "g7e.2xlarge": 2, "g7.2xlarge": 2, "g6e.2xlarge": 2}
SCORING_TYPE = "g7.8xlarge"
FINAL_ONLY = "jh-era2-final"   # D102 point 5: the us-east-1 margin box takes --final bookings only
PHYSICS_ONLY = ("p",)           # D102 point 6: P-class boxes (no RTX cores): physics-only / CPU work, never a record
PARTICLE_CAP = 3            # stage/laneweight.PARTICLE_CAP
WORKER_CAP = 4
DEFAULT_MIN, MAX_MIN = 30, 120
HARD_S = 12 * 3600          # a held booking (`run` pid, --hold-unit/--hold-pid, extend --worker) renews at most this
                            # long past its start (jh-booking-renew; 6 h before Nov 24)
HOLD_GRACE_S = 10 * 60      # a holder gone: its booking ends this long after a call first saw it gone
OVERRUN_GRACE_S = 10 * 60   # an overrun booking's stored expiry: rolled to now + this while its lanes still run
STALE_S = 180
STATUS_REFRESH_S = 240
AUTO_PORT_FROM, AUTO_PORT_TO = 9000, 9999
AVOID_PORTS = (8790, 8999)  # kit/validate/reference defaults + stage.lanes PORT0..PORT0+PORT_SPAN
ERA2_LAB_FLOOR = "eb78b70"  # Era-2 force sensing (docs/concepts/touch.md): every Era-2 task needs it or later
FAMILY_LAB = {               # the first lab commit whose lanes' server simulates the family (physical-ai-lab main)
    2: ("0d53845", "particle scenes in the lanes' server, lab_autonomy/particle_world.py"),
    4: ("d8ce01a", "cloth read + cable chains in world.deformable"),
}

_ssh_runner = None          # tests: fn(box_row, remote, timeout) -> (rc, out, err)


class Refused(Exception):
    pass


def now() -> float:
    return time.time()


def era2_dir() -> Path:
    return Path(os.environ.get("ERA2_DIR", "/data/jane-hegemon/era2"))


def book_path() -> Path:
    return era2_dir() / "bookings.json"


def status_path() -> Path:
    if os.environ.get("ERA2_STATUS"):
        return Path(os.environ["ERA2_STATUS"])
    return Path(os.environ.get("FLEET_DIR", "/data/jane-hegemon/fleet")) / "status.json"


def lab_src() -> Path:
    return Path(os.environ.get("JH_LAB_SRC", str(Path.home() / "src/physical-ai-lab")))


def utc(ts: float) -> str:
    return time.strftime("%H:%MZ", time.gmtime(ts))


# ------------------------------------------------------------------------------------------------ fleet status
def load_status(refresh: bool = True) -> dict:
    p = status_path()

    def read() -> dict:
        try:
            return json.loads(p.read_text())
        except (OSError, ValueError):
            return {"ts": 0, "boxes": []}

    st = read()
    if not refresh or os.environ.get("ERA2_NO_REFRESH") or now() - (st.get("ts") or 0) <= STALE_S:
        return st
    era2_dir().mkdir(parents=True, exist_ok=True)
    with open(era2_dir() / "status-refresh.lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)          # the holder is bounded by STATUS_REFRESH_S
        st = read()
        if now() - (st.get("ts") or 0) <= STALE_S:
            return st                            # another era2_box call refreshed it while we waited
        print(f"(fleet status is {int(now() - (st.get('ts') or 0))} s old: refreshing, up to {STATUS_REFRESH_S} s)",
              file=sys.stderr)
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "AWS_PAGER": ""}
        env.setdefault("AWS_PROFILE", "exowatt-sso")
        with contextlib.suppress(Exception):
            subprocess.run(["timeout", str(STATUS_REFRESH_S), sys.executable, "-m", "fleet", "status", "--no-quota"],
                           cwd=str(REPO), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=STATUS_REFRESH_S + 30)
        st = read()
        if now() - (st.get("ts") or 0) > STALE_S:
            print(f"(warning: fleet status still {int(now() - (st.get('ts') or 0))} s old; using it)", file=sys.stderr)
        return st


def is_era2(box: dict) -> bool:
    c = str(box.get("campaign") or "")
    return c.startswith(ERA2_PREFIX) and not any(c == n or c.startswith(n + "-") for n in NEVER)


def era2_boxes(st: dict) -> list[dict]:
    return [b for b in st.get("boxes") or [] if is_era2(b)]


def capacity(box: dict) -> int:
    return int(box.get("lanes") or TYPE_LANES.get(box.get("type") or "", 0))


def available(box: dict) -> bool:
    return box.get("state") == "running" and bool(box.get("ready"))


def scoring(box: dict) -> bool:
    return box.get("type") == SCORING_TYPE and str(box.get("region") or "").startswith("us-")


def box_class(box: dict) -> str:
    """What a box may be used for (D102): final (jh-era2-final: --final bookings only), scoring class (a US
    g7.8xlarge: final admission runs and iteration), physics-only (P class: no cameras, never a record), iteration
    only (every other type or region)."""
    if box.get("campaign") == FINAL_ONLY:
        return "final only"
    if scoring(box):
        return "scoring class"
    if str(box.get("type") or "").startswith(PHYSICS_ONLY):
        return "physics-only, never a record"
    return "iteration only (not scoring class)"


def owner_of(box: dict) -> str:
    c = str(box.get("campaign") or "")
    return c[3:] if c.startswith("jh-") else c          # jh-era2-f3-known -> era2-f3-known


def find_box(st: dict, box_id: str) -> dict:
    for b in st.get("boxes") or []:
        if b.get("id") == box_id or b.get("name") == box_id:
            if not is_era2(b):
                raise Refused(f"refused: {box_id} is campaign {b.get('campaign')!r}, not an Era-2 box (jh-era2-*)")
            return b
    raise Refused(f"refused: {box_id} is not in fleet status ({status_path()}): unknown box")


# ------------------------------------------------------------------------------------------------ bookings state
def _pid_start(pid: int) -> str | None:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def alive(b: dict) -> bool:
    pid = b.get("pid")
    return bool(pid) and _pid_start(int(pid)) is not None and _pid_start(int(pid)) == b.get("pid_start")


_unit_probe = None          # tests: fn(unit) -> bool (is the systemd user unit active?)


def unit_active(unit: str) -> bool:
    """Is the systemd user unit active? When systemctl cannot tell (no user bus, timeout), True: a probe failure never
    ends a booking (it stays bounded by HARD_S)."""
    if _unit_probe is not None:
        return bool(_unit_probe(unit))
    try:
        r = subprocess.run(["timeout", "10", "systemctl", "--user", "is-active", unit], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return True
    st = r.stdout.strip()
    if st in ("active", "activating", "reloading", "deactivating", "refreshing"):
        return True
    return st not in ("inactive", "failed", "unknown", "dead")   # anything else (empty: no bus): cannot tell


def holder_alive(b: dict) -> bool:
    """The booking's holder lives: its pid (a `run` wrapper or --hold-pid, same start time) or its --hold-unit."""
    if b.get("hold_unit"):
        return unit_active(str(b["hold_unit"]))
    return alive(b)


def ledger_path() -> Path:
    return Path(os.environ.get("FLEET_DIR", "/data/jane-hegemon/fleet")) / "stage-lanes.json"


def _in_unit(pid: int, unit: str) -> bool:
    u = unit if "." in unit else unit + ".service"
    try:
        return any(line.rstrip().endswith("/" + u) or ("/" + u + "/") in line
                   for line in Path(f"/proc/{pid}/cgroup").read_text().splitlines())
    except OSError:
        return False


def lanes_in_use(b: dict) -> str | None:
    """Local evidence (no ssh) that the booking's lanes still run: a lane in the fleet ledger on its box whose runner
    lives on this host and is the holder's. -> one line, or None."""
    try:
        led = json.loads(ledger_path().read_text())
    except (OSError, ValueError):
        return None
    import socket   # noqa: PLC0415
    host, tag, ports = socket.gethostname(), b.get("hold_ledger"), ports_of(b)
    for lane, e in sorted((led.get("lanes") or {}).items()):
        if not isinstance(e, dict) or e.get("box") != b.get("box"):
            continue
        r = e.get("runner") or {}
        try:
            pid = int(r.get("pid") or 0)
        except (TypeError, ValueError):
            continue
        if r.get("host") != host or pid <= 1 or _pid_start(pid) is None:
            continue
        if r.get("start") is not None and str(r.get("start")) != _pid_start(pid):
            continue
        why = None
        if tag and any(isinstance(v, str) and (v == tag or v.endswith(":" + tag)) for v in e.values()):
            why = f"tag {tag}"
        elif b.get("hold_unit") and _in_unit(pid, str(b["hold_unit"])):
            why = f"runner in unit {b['hold_unit']}"
        elif b.get("pid") and int(b["pid"]) == pid:
            why = "runner is the holder pid"
        elif isinstance(e.get("port"), int) and e["port"] in ports:
            why = f"port {e['port']} in the booked range"
        if why:
            return f"lane {lane} still running on {b['box']} (fleet ledger, runner pid {pid}: {why})"
    return None


def _judge(b: dict, t: float) -> bool:
    """Renew / end / mark one booking in place (caller holds the lock or passes a copy). -> keep it?"""
    start = float(b["start"])
    hard = start + HARD_S
    held = bool(b.get("hold_unit") or b.get("pid"))
    live = holder_alive(b) if held else False
    if b.get("hold_unit"):
        if live:
            b["hold_seen"], b["hold_gone"] = True, None
        elif b.get("hold_seen") and not b.get("hold_gone"):
            b["hold_gone"] = int(t)
    pending = bool(b.get("hold_unit")) and not b.get("hold_seen")
    if held and (live or pending) and t <= hard:
        b.setdefault("expiry0", b["expiry"])
        b["expiry"] = int(max(b["expiry"], min(t + MAX_MIN * 60, hard)))
    elif held and not live and not pending:
        if b.get("hold"):         # --hold-unit / --hold-pid: ends HOLD_GRACE_S after a call first saw it gone
            gone = b.get("hold_gone") or int(t)
            b["hold_gone"] = gone
            b["expiry"] = int(min(b["expiry"], gone + HOLD_GRACE_S))
        elif "expiry0" in b:      # a killed `run` wrapper: never shorter than the expiry it booked
            b["expiry"] = int(min(b["expiry"], max(b["expiry0"], t + HOLD_GRACE_S)))
    lapsed = bool(b.get("overrun")) or t > b["expiry"] or t > hard
    if not lapsed:
        return True
    ev = (f"holder {'unit ' + str(b['hold_unit']) if b.get('hold_unit') else 'pid ' + str(b.get('pid'))} alive"
          if live else lanes_in_use(b))
    if not ev:
        return False
    if not b.get("overrun"):
        b["overrun"], b["lapsed_at"] = True, int(min(b["expiry"], hard) if t > hard else b["expiry"])
    b["evidence"], b["checked"] = ev, int(t)
    b["expiry"] = int(max(b["expiry"], t + OVERRUN_GRACE_S))
    return True


def expired(b: dict, t: float) -> bool:
    """Pure: would the next bookings call drop b at time t? (scripts/era2_margin_watch.py imports this.)"""
    return not _judge(json.loads(json.dumps(b)), t)


@contextlib.contextmanager
def locked():
    """Exclusive flock; yields the bookings list (expired ones already dropped) and writes it atomically."""
    d = era2_dir()
    d.mkdir(parents=True, exist_ok=True)
    p = book_path()
    with open(str(p) + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            data = json.loads(p.read_text())
        except FileNotFoundError:
            data = {"bookings": []}
        t = now()
        before = {b.get("id"): b.get("expiry") for b in data.get("bookings", [])}
        data["bookings"] = [b for b in data.get("bookings", []) if _judge(b, t)]
        _log_renewals(before, data["bookings"], t)
        try:
            yield data["bookings"]
        except Refused:   # a refusal changed nothing: the renewals / overrun marks / drops above are still written
            _write(p, data)
            raise
        _write(p, data)


def _log_renewals(before: dict, bookings: list, t: float) -> None:
    """One dated line per held / overrun booking whose stored expiry this call rolled forward (jh-trace-lines, Nov 25):
    era2_dir()/renew.log `[ISO] renewed <id> to <ISO expiry> (<holder state>)`. A failed write never stops the call."""
    lines = []
    for b in bookings:
        old = before.get(b.get("id"))
        if old is not None and b.get("expiry", 0) > old:
            lines.append(f"[{utc_iso(t)}] renewed {b['id']} to {utc_iso(b['expiry'])} (box {b.get('box_name') or b['box']}, "
                         f"worker {b.get('worker')}, {hold_state(b, t) or ('run pid ' + str(b.get('pid')) if b.get('pid') else 'held')}" + (", OVERRUN" if b.get("overrun") else "") + ")")
    if lines:
        with contextlib.suppress(OSError):
            with open(era2_dir() / "renew.log", "a") as f:
                f.write("\n".join(lines) + "\n")


def utc_iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def _write(p: Path, data: dict) -> None:
    """Atomic write (tmp + rename); the caller holds the lock."""
    data["schema"] = "jane-hegemon.era2.bookings/v1"
    data["ts"] = int(now())
    tmp = f"{p}.tmp.{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, p)


def on_box(bookings: list, box_id: str) -> list:
    return [b for b in bookings if b["box"] == box_id]


def slots(bs: list) -> int:
    return sum(b["lanes"] * b["weight"] for b in bs)


def heavy(bs: list) -> int:
    return sum(b["lanes"] for b in bs if b["weight"] > 1)


def ports_of(b: dict) -> range:
    return range(b["port0"], b["port0"] + b["ports"])


def next_expiry(bs: list) -> str:
    if not bs:
        return "none booked"
    b = min(bs, key=lambda x: x["expiry"])
    mins = max(0, int((b["expiry"] - now()) // 60))
    held = " (its run is still alive)" if alive(b) and b["expiry"] < now() else ""
    return f"next booking ends {utc(b['expiry'])} (in {mins} min, {b['worker']} {b['id']}){held}"


def auto_port0(bs: list, n: int) -> int:
    used = [ports_of(b) for b in bs]
    for p in range(AUTO_PORT_FROM, AUTO_PORT_TO - n + 2, 10):
        r = range(p, p + n)
        if not any(set(r) & set(u) for u in used):
            return p
    raise Refused("refused: no free port range in 9000-9999 on this box")


def fits(bs: list, cap: int, lanes: int, weight: int) -> str | None:
    """None when it fits, else why not."""
    need = lanes * weight
    if slots(bs) + need > cap:
        return f"{cap - slots(bs)} of {cap} slots free, you asked {need}"
    if weight > 1 and heavy(bs) + lanes > PARTICLE_CAP:
        return f"particle/deformable lanes: {heavy(bs)} of {PARTICLE_CAP} booked, you asked {lanes}"
    return None


def make_booking(bookings: list, box: dict, worker: str, lanes: int, weight: int = 1, port0: int | None = None,
                 ports: int | None = None, minutes: int = DEFAULT_MIN, final: bool = False, purpose: str = "",
                 pid: int | None = None, imported: bool = False, hold_unit: str | None = None,
                 hold_pid: int | None = None, hold_ledger: str | None = None) -> dict:
    """Validate and append one booking (caller holds the lock). Raises Refused."""
    bid, cap = box["id"], capacity(box)
    if hold_unit and (hold_pid or pid):
        raise Refused("refused: --hold-unit and --hold-pid (or run) together: one holder per booking")
    if hold_pid:
        if int(hold_pid) <= 1 or _pid_start(int(hold_pid)) is None:
            raise Refused(f"refused: --hold-pid {hold_pid} is not a live process on this host")
        pid = int(hold_pid)
    if lanes < 1 or weight not in (1, 2):
        raise Refused("refused: --lanes >= 1 and --weight 1 or 2")
    if not imported and not available(box):
        raise Refused(f"refused: {bid} is {box.get('state')}, ready={bool(box.get('ready'))}: "
                      "only a running + ready box (fleet status) takes bookings")
    if box.get("campaign") == FINAL_ONLY and not final:
        raise Refused(f"refused: {bid} ({FINAL_ONLY}, the us-east-1 margin box, D102) takes --final bookings only: "
                      "do iteration on a pool box")
    if final and not scoring(box):
        raise Refused(f"refused --final on {bid} ({box.get('type')}, {box.get('region')}): final admission records "
                      "must come from the scoring class (a US g7.8xlarge)")
    minutes = max(1, min(MAX_MIN, int(minutes)))
    ports = int(ports or lanes)
    bs = on_box(bookings, bid)
    why = fits(bs, cap, lanes, weight)
    if why and not imported:
        msg = f"refused: {bid} over capacity: {why}; {next_expiry(bs)}"
        if final:
            nonfinal = [b for b in bs if not b.get("final")]
            if nonfinal and not fits([b for b in bs if b.get("final")], cap, lanes, weight):
                msg += ("; it fits only if these non-final bookings yield (finals have priority; ask them, nothing is "
                        "evicted): " + ", ".join(f"{b['worker']} {b['id']} {b['lanes']}x{b['weight']}" for b in nonfinal))
        raise Refused(msg)
    if not imported:
        mine = sum(b["lanes"] for b in bs if b["worker"] == worker)
        others = [b for b in bs if b["worker"] != worker]
        if others and mine + lanes > WORKER_CAP:
            raise Refused(f"refused: {worker} would hold {mine + lanes} lanes on {bid}; at most {WORKER_CAP} per worker "
                          f"per box while others book it ({', '.join(sorted({b['worker'] for b in others}))})")
    if port0 is None:
        port0 = auto_port0(bs, ports)
    rng = set(range(port0, port0 + ports))
    for b in bs:
        if rng & set(ports_of(b)):
            if imported:
                print(f"warning: imported {worker} ports {port0}-{port0 + ports - 1} overlap {b['worker']} {b['id']}",
                      file=sys.stderr)
                break
            raise Refused(f"refused: ports {port0}-{port0 + ports - 1} overlap {b['worker']} {b['id']} "
                          f"({b['port0']}-{b['port0'] + b['ports'] - 1}) on {bid}; omit --port0 to get a free range")
    if why:
        print(f"warning: imported booking puts {bid} over capacity ({why})", file=sys.stderr)
    t = now()
    b = {"id": f"b{time.strftime('%H%M', time.gmtime(t))}-{secrets.token_hex(2)}", "worker": worker, "box": bid,
         "box_name": box.get("name"), "type": box.get("type"), "region": box.get("region"), "lanes": int(lanes),
         "weight": int(weight), "port0": int(port0), "ports": ports, "final": bool(final), "purpose": purpose,
         "start": int(t), "expiry": int(t + minutes * 60), "pid": pid,
         "pid_start": _pid_start(pid) if pid else None}
    if hold_unit or hold_pid:
        b.update(hold="unit" if hold_unit else "pid", hold_unit=hold_unit or None, hold_seen=False, hold_gone=None,
                 hard_end=int(t + HARD_S))
    if hold_ledger:
        b["hold_ledger"] = str(hold_ledger)
    bookings.append(b)
    return b


# ------------------------------------------------------------------------------------------------ lab pin
def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["timeout", "20", "git", "-C", str(lab_src()), *args], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, timeout=40)


def task_lab_need(tid: str) -> tuple[str, str]:
    """(commit, why) for a task (TID: ./tasks/TID, i.e. your worktree, then this checkout's; or a task dir path): task.json `lab_commit` when it records one; else particle/deformable families (2, 4):
    FAMILY_LAB; else any Era-2 task (has `family`): eb78b70."""
    cands = [Path(tid) / "task.json"] if "/" in tid else [Path.cwd() / "tasks" / tid / "task.json",
                                                          REPO / "tasks" / tid / "task.json"]
    tj = next((c for c in cands if c.is_file()), cands[-1])
    tid = tj.parent.name
    try:
        t = json.loads(tj.read_text())
    except (OSError, ValueError):
        raise Refused(f"refused: {tj} not found or unreadable: pass --lab-commit")
    if t.get("lab_commit"):
        return str(t["lab_commit"]), f"{tid} task.json lab_commit"
    fam = t.get("family")
    if fam in FAMILY_LAB:
        c, what = FAMILY_LAB[fam]
        return c, f"{tid} family {fam}: {what} (physical-ai-lab {c}+)"
    if fam is not None:
        return ERA2_LAB_FLOOR, f"{tid} Era-2 family {fam} (force sensing, physical-ai-lab {ERA2_LAB_FLOOR}+)"
    raise Refused(f"refused: {tid} records no lab commit and no Era-2 family: pass --lab-commit")


def host_lab(box: dict) -> tuple[str | None, str]:
    """(full or short commit of the box's lab tree, detail) from ~/jh/READY.json + ~/jh/lab/<c>/.jh-snapshot.json."""
    script = ("c=$(python3 -c 'import json,os;print(json.load(open(os.path.expanduser(\"~/jh/READY.json\")))"
              ".get(\"lab_commit\") or \"\")' 2>/dev/null); echo \"READY=$c\"; "
              "[ -n \"$c\" ] && printf 'SNAP=%s\\n' \"$(head -c 4000 ~/jh/lab/$c/.jh-snapshot.json 2>/dev/null | tr -d '\\n')\"; true")
    remote = "bash -c " + shlex.quote(script)
    if _ssh_runner is not None:
        rc, out, err = _ssh_runner(box, remote, 30)
    else:
        sys.path.insert(0, str(REPO))
        from fleet import health   # the fleet's ssh: BatchMode, ConnectTimeout, pinned host key, remote+local timeout
        if not box.get("ip"):
            return None, f"{box['id']} has no ip in fleet status"
        argv = health.ssh_argv(box["ip"], box["id"], remote, 30)
        try:
            p = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60,
                               env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
            rc, out, err = p.returncode, p.stdout, p.stderr
        except subprocess.TimeoutExpired:
            rc, out, err = 124, "", "local timeout"
    if rc != 0:
        return None, f"ssh to {box['id']} failed (rc {rc}: {(err or '').strip()[-160:]})"
    ready = snap = ""
    for line in (out or "").splitlines():
        if line.startswith("READY="):
            ready = line[6:].strip()
        elif line.startswith("SNAP="):
            snap = line[5:].strip()
    if not ready:
        return None, f"{box['id']} has no ~/jh/READY.json lab_commit (never prepared: python3 -m stage prepare)"
    with contextlib.suppress(ValueError):
        full = json.loads(snap).get("repo_commit") if snap else None
        if full:
            return full, f"READY.json lab_commit {ready}, tree ~/jh/lab/{ready} repo_commit {full[:12]}"
    return ready, f"READY.json lab_commit {ready} (no snapshot record)"


def labcheck(box: dict, need: str) -> tuple[bool, str]:
    host, detail = host_lab(box)
    if host is None:
        return False, f"FAIL: cannot read the host lab tree: {detail}; the guest must not start"
    if host.startswith(need) or need.startswith(host):
        return True, f"PASS: host lab tree is at {host[:7]} = {need} ({detail})"
    rv = _git("rev-parse", "--verify", "--quiet", need + "^{commit}")
    if rv.returncode != 0:
        return False, f"FAIL: {need} is not a commit in {lab_src()} (fetch it there, read-only, or check the sha)"
    r = _git("merge-base", "--is-ancestor", need, host)
    if r.returncode == 0:
        return True, f"PASS: host lab tree {host[:7]} contains {need} ({detail})"
    own = owner_of(box)
    return False, (f"FAIL: host lab tree is at {host[:7]}, older than or unrelated to {need}: the guest must not start. "
                   f"The box owner ({own}) updates it with `python3 -m stage prepare --box {box['id']} --lab-commit "
                   f"<{need} or later>` (adds ~/jh/lab/<commit>/ beside the old tree; READY.json then names it): ask "
                   f"them; never prepare another worker's box yourself")


def resolve_need(a) -> tuple[str | None, str]:
    if getattr(a, "lab_commit", None):
        return a.lab_commit, "--lab-commit"
    if getattr(a, "task", None):
        return task_lab_need(a.task)
    return None, ""


# ------------------------------------------------------------------------------------------------ commands
def cmd_list(a) -> int:
    st = load_status(not a.no_refresh)
    with locked() as bookings:
        bks = list(bookings)
    age = int(now() - (st.get("ts") or 0))
    print(f"Era-2 boxes (fleet status {age} s old; bookings {book_path()})")
    t = now()
    for box in sorted(era2_boxes(st), key=lambda b: (b.get("campaign") or "", b.get("name") or "")):
        bs = on_box(bks, box["id"])
        cap = capacity(box)
        tags = [x for x, ok in ((box_class(box), True), ("pool", box.get("campaign") == "jh-era2-pool")) if ok]
        tags = [f"[{x}]" for x in tags]
        avail = "available" if available(box) else f"UNAVAILABLE ({box.get('state')}, ready={bool(box.get('ready'))})"
        print(f"{box['id']}  {box.get('name')}  {box.get('type')} {box.get('region')}  {avail}  capacity {cap}  "
              f"booked {slots(bs)}  free {max(0, cap - slots(bs))}  particle {heavy(bs)}/{PARTICLE_CAP}"
              + (f"  {' '.join(tags)}" if tags else ""))
        for b in sorted(bs, key=lambda x: x["port0"]):
            left = int((b["expiry"] - t) // 60)
            state = hold_state(b, t)
            print(f"    {b['id']}  {b['worker']}  {b['lanes']} lane(s) x{b['weight']}  ports {b['port0']}-"
                  f"{b['port0'] + b['ports'] - 1}  " + ("OVERRUN" if b.get("overrun") else f"{left} min left")
                  + (" (run alive)" if alive(b) and not b.get("hold") else "") + (f" ({state})" if state else "")
                  + ("  FINAL" if b.get("final") else "") + (f"  {b['purpose']}" if b.get("purpose") else ""))
    over = [b for b in bks if b.get("overrun")]
    if over:
        print("OVERRUN (lapsed, lanes still running by local evidence; kept, their slots stay taken): " + "; ".join(
            f"{b['id']} {b['worker']} {b['lanes']} lane(s) on {b['box']} lapsed {utc(b.get('lapsed_at') or b['expiry'])}: "
            f"{b.get('evidence')}" for b in over))
    return 0


def hold_state(b: dict, t: float) -> str:
    """What holds a booking, for list/show: '' for a plain booking."""
    if b.get("overrun"):
        return f"lapsed {utc(b.get('lapsed_at') or b['expiry'])}; {b.get('evidence')}"
    end = f"renewable to {utc(float(b['start']) + HARD_S)}"
    if b.get("hold_unit"):
        u = b["hold_unit"]
        if b.get("hold_gone"):
            return f"unit {u} gone {utc(b['hold_gone'])}: ends {utc(b['expiry'])}"
        return f"held by unit {u}, {end}" if b.get("hold_seen") else f"waiting for unit {u} to start, {end}"
    if b.get("hold") == "pid":
        if b.get("hold_gone"):
            return f"pid {b.get('pid')} gone {utc(b['hold_gone'])}: ends {utc(b['expiry'])}"
        return f"held by pid {b.get('pid')}, {end}"
    if b.get("renewed_by"):
        return f"renewed by {b['renewed_by']}, {end}"
    return ""


def _book(a, pid: int | None = None) -> dict:
    st = load_status(not getattr(a, "no_refresh", False))
    box = find_box(st, a.box)
    need, why = resolve_need(a)
    if need:   # before taking the lock: ssh is slow
        ok, line = labcheck(box, need)
        print(f"lab check ({why}): {line}")
        if not ok:
            raise Refused(f"refused: lab check failed for {box['id']}")
    with locked() as bookings:
        b = make_booking(bookings, box, a.worker, a.lanes, a.weight, a.port0, a.ports, a.minutes, a.final,
                         a.purpose or "", pid=pid, imported=getattr(a, "imported", False),
                         hold_unit=getattr(a, "hold_unit", None), hold_pid=getattr(a, "hold_pid", None),
                         hold_ledger=getattr(a, "hold_ledger", None))
    if os.environ.get("ERA2_TIE_SHUTOFF", "1") != "0":   # outside the lock: fleet extend is slow
        # a held booking may run to its hard end (12 h; the fleet guard caps the tag at now + 12 h): the box must not
        # power off under it (Addendum 1); a plain booking: its expiry, as before
        print(tie_shutoff(box, b.get("hard_end") or b["expiry"]), file=sys.stderr)
    return b


# Addendum 1 to brief era2-freeze-l10 (Nov 24 10:36Z): four Era-2 boxes powered off on their 4 h shutoff tags while
# bookings (two FINAL runs) were live. A booking now pushes its box's exowatt:shutoff-at to at least the booking's end +
# SHUTOFF_PAD_S (python3 -m fleet extend --box, which tags, records and verifies), never shortening it and never past the
# fleet guard's 12 h cap. A failure is a warning on stderr: the booking itself stands.
SHUTOFF_PAD_S = 30 * 60
SHUTOFF_CAP_S = 12 * 3600


def shutoff_wanted(box: dict, expiry: float, t: float | None = None) -> float | None:
    """Hours to pass `fleet extend --box` so the box's shutoff covers expiry + the pad, or None when its current
    deadline already does (never shorten). Capped at the guard's 12 h from now."""
    t = now() if t is None else t
    want = min(float(expiry) + SHUTOFF_PAD_S, t + SHUTOFF_CAP_S)
    have = box.get("deadline")
    if isinstance(have, (int, float)) and have >= want:
        return None
    return max(round((want - t) / 3600, 3), 0.01)


def tie_shutoff(box: dict, expiry: float, runner=subprocess.run) -> str:
    """Push box's shutoff tag to cover the booking (see SHUTOFF_PAD_S). -> one line for the log."""
    h = shutoff_wanted(box, expiry)
    if h is None:
        return f"shutoff tag of {box['id']} already covers the booking ({utc(box['deadline'])})"
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "AWS_PAGER": ""}
    env.setdefault("AWS_PROFILE", "exowatt-sso")
    try:
        r = runner(["timeout", "300", sys.executable, "-m", "fleet", "extend", "--box", box["id"], "--hours", str(h)],
                   cwd=str(REPO), env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=330)
        rc = r.returncode
    except (OSError, subprocess.SubprocessError) as e:
        rc, r = -1, None
        print(f"warning: shutoff tag of {box['id']} not pushed: {type(e).__name__}: {e}", file=sys.stderr)
    if rc:
        tail = ((r.stderr or r.stdout) if r is not None else "")[-200:]
        print(f"warning: shutoff tag of {box['id']} not pushed (fleet extend rc {rc}): {tail}", file=sys.stderr)
        return f"shutoff tag of {box['id']}: NOT pushed (rc {rc})"
    return f"shutoff tag of {box['id']} pushed to now + {h} h (booking end + {SHUTOFF_PAD_S // 60} min)"


def show(b: dict) -> str:
    return (f"booked {b['id']}: {b['worker']} {b['lanes']} lane(s) x{b['weight']} on {b['box']} ({b['type']}, "
            f"{b['region']}) ports {b['port0']}-{b['port0'] + b['ports'] - 1} (--port0 {b['port0']}) until "
            f"{utc(b['expiry'])}" + (" FINAL" if b["final"] else "")
            + (f" ({hold_state(b, now())}; ends 10 min after it is gone)" if b.get("hold") else ""))


def keep_tags_spawn(box_id: str) -> None:
    """Detached `python3 -m fleet keep-tags --box ID` (log: $FLEET_DIR/tag-keeper.log): the fleet's keeper moves the box's
    shutoff tag ahead of all its live bookings, in every store. Never blocks; tests replace it."""
    log = Path(os.environ.get("FLEET_DIR", "/data/jane-hegemon/fleet")) / "tag-keeper.log"
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "AWS_PAGER": ""}
    env.setdefault("AWS_PROFILE", "exowatt-sso")
    with open(log, "a") as out:
        subprocess.Popen(["timeout", "300", sys.executable, "-m", "fleet", "keep-tags", "--box", box_id],
                         cwd=str(REPO), env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                         start_new_session=True)


_keeper_spawn = keep_tags_spawn


def keep_tags_after_booking(box_id: str) -> None:
    """Bookings auto-extend their box's tag (Nov 28, after setsk-1 auto-offed at its tag under live bookings): run the
    fleet keeper for the booked box. A failure is a warning: the booking stands (the keeper's */5 cron retries)."""
    if os.environ.get("ERA2_TIE_SHUTOFF", "1") == "0" or os.environ.get("ERA2_KEEP_TAGS", "1") == "0":
        return
    try:
        _keeper_spawn(box_id)
    except Exception as e:  # noqa: BLE001 - never fail the booking
        print(f"warning: fleet keep-tags --box {box_id} not started: {type(e).__name__}: {e}", file=sys.stderr)


def cmd_book(a) -> int:
    b = _book(a)
    keep_tags_after_booking(b["box"])
    print(show(b))
    print(f"release: python3 scripts/era2_box.py release --id {b['id']}")
    return 0


def cmd_labcheck(a) -> int:
    st = load_status(not a.no_refresh)
    box = find_box(st, a.box)
    need, why = resolve_need(a)
    if not need:
        raise Refused("refused: --lab-commit or --task is needed")
    ok, line = labcheck(box, need)
    print(f"lab check ({why}): {line}")
    return 0 if ok else 2


def cmd_release(a) -> int:
    with locked() as bookings:
        if a.id:
            gone = [b for b in bookings if b["id"] == a.id]
        elif a.worker and a.box:
            gone = [b for b in bookings if b["worker"] == a.worker and b["box"] == a.box]
        else:
            raise Refused("refused: --id B, or --worker W --box i-...")
        bookings[:] = [b for b in bookings if b not in gone]
    print("released " + (", ".join(f"{b['id']} ({b['worker']} {b['lanes']} lanes on {b['box']})" for b in gone)
                         or "nothing (no such live booking)"))
    return 0


def cmd_extend(a) -> int:
    with locked() as bookings:
        b = next((x for x in bookings if x["id"] == a.id), None)
        if b is None:
            raise Refused(f"refused: no live booking {a.id}")
        t = now()
        want = max(b["expiry"], t) + max(1, int(a.minutes)) * 60
        if getattr(a, "worker", None):   # the holder renews: past start + 120 min, <= 120 min ahead, <= start + 12 h
            if a.worker != b["worker"]:
                raise Refused(f"refused: {a.id} is held by {b['worker']}, not {a.worker}: only its holder renews it")
            if t > float(b["start"]) + HARD_S:
                raise Refused(f"refused: {a.id} started {utc(b['start'])}: a booking is renewable at most "
                              f"{HARD_S // 3600} h after its start; book again")
            new = int(min(want, t + MAX_MIN * 60, float(b["start"]) + HARD_S))
            b["expiry"], b["renewed_by"] = max(int(b["expiry"]) if not b.get("overrun") else 0, new), a.worker
            for k in ("overrun", "lapsed_at", "evidence", "checked"):
                b.pop(k, None)
            note = (f"renewed by its holder: at most {MAX_MIN} min ahead, renewable to "
                    f"{utc(float(b['start']) + HARD_S)} ({HARD_S // 3600} h after its start)")
        else:
            b["expiry"] = int(max(b["expiry"], min(want, b["start"] + MAX_MIN * 60)))
            note = (f"at most {MAX_MIN} min after its start {utc(b['start'])}; its holder renews past that with "
                    f"extend --id {b['id']} --minutes {MAX_MIN} --worker {b['worker']}")
    print(f"{b['id']} now ends {utc(b['expiry'])} ({note})")
    if os.environ.get("ERA2_TIE_SHUTOFF", "1") != "0":
        with contextlib.suppress(Refused, KeyError, StopIteration):
            print(tie_shutoff(find_box(load_status(False), b["box"]), b["expiry"]), file=sys.stderr)
    return 0


def fill(cmd: list[str], b: dict) -> list[str]:
    sub = {"{box}": b["box"], "{port0}": str(b["port0"]), "{lanes}": str(b["lanes"]), "{ports}": str(b["ports"]),
           "${ERA2_BOX}": b["box"], "${ERA2_PORT0}": str(b["port0"]), "${ERA2_LANES}": str(b["lanes"]),
           "$ERA2_BOX": b["box"], "$ERA2_PORT0": str(b["port0"]), "$ERA2_LANES": str(b["lanes"])}
    out = []
    for arg in cmd:
        for k, v in sub.items():
            arg = arg.replace(k, v)
        out.append(arg)
    return out


def cmd_run(a) -> int:
    cmd = list(a.cmd)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        raise Refused("refused: run needs a command after --")
    b = _book(a, pid=os.getpid())
    print(show(b), flush=True)
    argv = fill(cmd, b)
    env = {**os.environ, "ERA2_BOX": b["box"], "ERA2_PORT0": str(b["port0"]), "ERA2_LANES": str(b["lanes"]),
           "ERA2_BOOKING": b["id"]}
    child = None
    rc = 1

    def forward(sig, _frm):
        if child is not None and child.poll() is None:
            with contextlib.suppress(OSError):
                child.send_signal(sig)
        raise KeyboardInterrupt

    old = {s: signal.signal(s, forward) for s in (signal.SIGTERM, signal.SIGHUP)}
    try:
        print("run: " + shlex.join(argv), flush=True)
        child = subprocess.Popen(argv, env=env)
        while True:
            try:
                rc = child.wait()
                break
            except KeyboardInterrupt:     # SIGINT reaches the child via the terminal; TERM/HUP were forwarded
                try:
                    rc = child.wait(timeout=60)
                except subprocess.TimeoutExpired:
                    child.kill()
                    rc = child.wait()
                break
    except FileNotFoundError as e:
        print(f"run: {e}", file=sys.stderr)
        rc = 127
    finally:
        for s, h in old.items():
            signal.signal(s, h)
        with locked() as bookings:
            bookings[:] = [x for x in bookings if x["id"] != b["id"]]
        print(f"released {b['id']} (command exit {rc})", flush=True)
    return rc if rc >= 0 else 128 - rc


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="era2_box.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd_name", required=True)
    ls = sub.add_parser("list")
    ls.add_argument("--no-refresh", action="store_true")
    ls.set_defaults(fn=cmd_list)

    def booking_args(p):
        p.add_argument("--worker", required=True)
        p.add_argument("--box", required=True)
        p.add_argument("--lanes", type=int, required=True)
        p.add_argument("--weight", type=int, default=1, choices=(1, 2), help="2 = particle/deformable lane")
        p.add_argument("--port0", type=int)
        p.add_argument("--ports", type=int, help="port count (default: one per lane)")
        p.add_argument("--minutes", type=int, default=DEFAULT_MIN, help=f"default {DEFAULT_MIN}, max {MAX_MIN}")
        p.add_argument("--final", action="store_true", help="a final admission run (US g7.8xlarge only)")
        p.add_argument("--lab-commit")
        p.add_argument("--task", help="TID: the lab commit its stages need (task.json lab_commit, else by family)")
        p.add_argument("--purpose", default="")
        p.add_argument("--no-refresh", action="store_true")
        p.add_argument("--hold-ledger", help="the holder's tag in the fleet ledger (a rehearsal's --out, the arm's "
                       "work dir): its live lanes on the box keep a lapsed booking as overrun")

    bk = sub.add_parser("book")
    booking_args(bk)
    hg = bk.add_mutually_exclusive_group()
    hg.add_argument("--hold-unit", help=f"held while this systemd user unit runs (or until it starts), at most "
                    f"{HARD_S // 3600} h; ends 10 min after it is gone")
    hg.add_argument("--hold-pid", type=int, help=f"held while this pid (on this host) lives, at most {HARD_S // 3600} h; "
                    "ends 10 min after it is gone")
    bk.add_argument("--imported", action="store_true", help=argparse.SUPPRESS)
    bk.set_defaults(fn=cmd_book)
    lc = sub.add_parser("labcheck")
    lc.add_argument("--box", required=True)
    lc.add_argument("--lab-commit")
    lc.add_argument("--task")
    lc.add_argument("--no-refresh", action="store_true")
    lc.set_defaults(fn=cmd_labcheck)
    rl = sub.add_parser("release")
    rl.add_argument("--id")
    rl.add_argument("--worker")
    rl.add_argument("--box")
    rl.set_defaults(fn=cmd_release)
    ex = sub.add_parser("extend")
    ex.add_argument("--id", required=True)
    ex.add_argument("--minutes", type=int, required=True)
    ex.add_argument("--worker", help="the holder's name: renew past start + 120 min (<= 120 min ahead, <= 12 h)")
    ex.set_defaults(fn=cmd_extend)
    rn = sub.add_parser("run")
    booking_args(rn)
    rn.add_argument("cmd", nargs=argparse.REMAINDER)
    rn.set_defaults(fn=cmd_run)
    return ap


def main(argv: list[str] | None = None) -> int:
    a = parser().parse_args(argv)
    try:
        return a.fn(a)
    except Refused as e:
        print(str(e))
        return 2


if __name__ == "__main__":
    sys.exit(main())
