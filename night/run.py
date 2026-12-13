"""The crystallizer night: one candidate's L3 dream, end to end.

    from night.run import run_night
    res = run_night(round_dir, library_in, shift_dirs, harness_dir, settings, rehearse_fn,
                    library_out=..., events_path=..., candidate=...)
    -> {library_out, shipped, report, usd, wall_s, rehearsal: {wins, losses, n, orders}, ...}

1. Build a veiled workspace for user `jane` (veil.logs + veil.reading): today's train shift logs as work orders,
   the current library (runnable reading copy), API references, the `rehearse` client, a README.
2. Run `phi -p` as Jane inside bubblewrap (night.sandbox): Opus 5.5 at effort high through the Exowatt gateway, the
   candidate's AGENT.md + crystallizer SKILL.md + recipe values as the system prompt, tools read/bash/edit/write,
   wall cap = recipe night_max_min (exam `night.cap_min`, lineage 13+, when present: night_cap_min). The only
   network route is the gateway.
3. Serve `rehearse` requests (night.spool) with the injected rehearse_fn(cells, library_pkg_dir, baseline_pkg_dir)
   -> {"new": rows, "old": rows}; Jane only ever sees the veiled per-order table.
4. Ship rule, enforced here: library_out = the snapshot of Jane's library that the LAST completed rehearsal ran, only
   if that rehearsal had wins - losses >= recipe ship.wins_minus_losses_min (floor 0), covered at least
   ship.full_set_frac of the day's orders (capped by max_cells), has a new rK+1.py, and its test_rK+1.py passes in
   the sandbox. Otherwise library_out = library_in (shipped false).
   Lineage 3+ (`rule` = the exam's `night` key, D34): every rehearsal repeats its discordant orders
   rule.rerun_discordant more times on both libraries and counts majorities (night.spool), and the bar is
   max(rule.ship_floor, the recipe's). rule None (lineages 1-2): the old rule, byte for byte.
   L13/L14 dynamics orders (a rehearsal row with `dyn` + `score`, night.spool _wl): a win at new - current run score
   >= 0.1, a loss at <= -0.1, else a tie, repeated as the median run score of a majority; the same wins - losses
   bar. In L13 a day ran no dynamics cells; in L14 (R2-FA2-B, `exam["dynamics"]["train"]`), a day runs 6 separately
   authored roll-stop practice orders (3 latency conditions x 2 reps, L2 off on dynamics lanes), veils them with a
   fixed allowlist (`veil.logs.DYN_ORDER_FIELDS`), and includes them in rehearsals and the ship rule.
   rule.hard_cap (lineage 3+, D42): the night's wall cap is hard and includes in-flight rehearsals. One deadline
   D = start + night_max_min: Jane is stopped at D, every rehearsal job (first pass and repeats) is bounded by D, a
   rehearsal not finished by D ends "cutoff" and never counts, and the driver waits for its rehearsals only until
   D + 2 min (no rehearsal thread outlives the night holding lanes).
   rule.defer_gate (lineage 3+, D43) = {"ratio": R, "slack": S}: the deciding rehearsal must also show, over every
   shift pair it ran (first pass + repeats, both libraries valid on the same order), the new library's mean
   would-defer per shift (stage row l1_unsure: the library's answers L2 on would hand to Jev, counted with L2 off by
   floor.escalation) <= the old library's x R + S; otherwise the night does not ship ("defer gate: ...").
5. Lint Jane's library and night report (hits reported, not fatal), copy everything to round_dir/night/, emit
   dream-started / dream-finished (+ veil-violation) to events.jsonl, price the night from phi's usage.

The single-machine demo (docs/reference/llm-config.md): JH_NIGHT_ISOLATION=local makes stage/round.py pass
local_night()'s LocalIsolation (no sudo, bubblewrap or `jane` user; the agent runs as the caller in the workspace)
and the agent JANE_NIGHT_AGENT names: builtin (night/agent.py on the JANE_LLM_* endpoint), pi (upstream pi with a
generated models.json) or scripted (night/scripted_agent.py, no model, cost 0). JH_DEMO_NIGHT_MIN shortens the wall
cap and is refused on a lineage-N run dir. Unset: the production night above, unchanged.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import inspect
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from veil.core import VeilError, allow_rules, lint
from veil.logs import OUTSIDE, VeilWriter, WorkOrderMap, build_shiftlogs, exam_reflex_key, hits
from veil.reading import copy_library, write_references
from night import sandbox as SB
from night.spool import CLIENT, RehearsalService, tree_sha

REPO = Path(__file__).resolve().parents[1]
MODEL = "claude-opus-5-5"
THINKING = "high"
TOOLS = "read,bash,edit,write"
# D94: the night's brief never rides on Jane's argv (her /proc cmdline): `pkill -f lab-check` from her own shell matched
# the system prompt there and ended her night (lineage 7, g4-9bda2d8e497b910e.n1, rc 143 at 850 s). The system prompt
# is a read-only file in her sandbox (`--system-prompt <path>`), the task prompt her phi's stdin (no message argument).
PROMPT_DIR = "prompt"            # <night dir>/prompt: system-prompt.md, task.md (driver-owned, ro-bound for Jane)
PROMPT_INSIDE = "/opt/prompt"     # where Jane's sandbox sees it
DEFAULT_COST = {"input": 4.0, "output": 20.0, "cacheRead": 0.2, "cacheWrite": 5.0}  # USD / M tokens (gateway list)

RECIPE_DEFAULTS = {"night_max_min": 120, "max_rehearsals": 3, "max_cells": 84,
                   "ship": {"wins_minus_losses_min": 0, "full_set_frac": 1.0},
                   "unit_check_max_min": 15, "rehearse_wait_max_min": 90}
# lineage 3+ (exam `night`): what a rehearsal's score adds when discordant orders are repeated (night.spool.score_repeated)
REPEAT_KEYS = ("first_pass_wins", "first_pass_losses", "first_pass_paired", "reran", "repeats_run")
# D42 (hard cap): a rehearsal thread still alive 2 min after the night's deadline is stopping its lanes over ssh (each
# lane job stops at the deadline); the driver waits this much longer for it rather than leave it holding lanes
ORPHAN_GRACE_S = 900


def log(msg: str) -> None:
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} night: {msg}", file=sys.stderr, flush=True)


def recipe_value(recipe: dict, path: str, default=None):
    cur = recipe
    for k in path.split("."):
        if not isinstance(cur, dict) or k not in cur:
            d = RECIPE_DEFAULTS
            for kk in path.split("."):
                d = d.get(kk) if isinstance(d, dict) else None
            return default if d is None else d
        cur = cur[k]
    return cur


def lib_versions(pkg: Path) -> list[int]:
    return sorted(int(m.group(1)) for p in (Path(pkg) / "library").glob("r*.py")
                  if (m := re.fullmatch(r"r(\d+)\.py", p.name)))


def files_sha(d: Path) -> str:
    """Same digest as stage/round.py files_sha (8 hex)."""
    h = hashlib.sha256()
    for p in sorted(x for x in Path(d).rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        h.update(str(p.relative_to(d)).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()[:8]


# ---------------------------------------------------------------------------------------------------- events
@dataclass
class Events:
    path: Path | None
    candidate: str | None
    night: int | None = None   # D27: which of the candidate's independent nights (absent when it has one)

    def emit(self, event: str, **fields) -> dict:
        gen = os.environ.get("JH_GEN")
        ev = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event,
              "gen": int(gen) if gen and gen.isdigit() else gen, "examDigest": os.environ.get("JH_EXAM_DIGEST"),
              "candidate": self.candidate, **({"night": self.night} if self.night is not None else {}), **fields}
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a") as f:
                f.write(json.dumps(ev, default=str) + "\n")
        return ev

    def violations(self, surface: str, writer_summary: dict, cap: int = 50) -> int:
        n = 0
        for v in writer_summary.get("violations", [])[:cap]:
            rule = "outside-path" if any(OUTSIDE.search(w) for w in v["words"]) else "vocabulary"
            self.emit("veil-violation", surface=surface, rule=rule, where=v["where"], words=v["words"][:10],
                      action=v["action"], n=v["n"])
            n += 1
        return n


# ---------------------------------------------------------------------------------------------------- isolation
class Isolation:
    """Where Jane runs. Real nights: BwrapIsolation (user jane, bubblewrap). Tests: LocalIsolation (no sandbox)."""

    work_inside = SB.S_WORK
    spool_inside = SB.S_WORK + "/.rehearse"
    extra_ro: tuple = ()          # lineage 4+ (night.library, D56): (host, sandbox) read-only binds for Jane's sandbox
    extra_rw: tuple = ()          # ... read-write binds (the build cache)
    extra_env: tuple = ()         # ... (name, value) pairs (the build environment)
    extra_slice: str | None = None  # ... the night's own memory slice (shared with the code gate's sandboxes)

    def prepare(self, night_dir: Path) -> None: ...
    def handover(self) -> None: ...
    def agent(self, cmd: list[str], *, timeout_s: float, stdout, stderr, env: dict,
              stdin_file: Path | None = None) -> subprocess.Popen: ...   # D94: stdin_file -> the agent's stdin
    def run_tests(self, pkg: Path, test: str, module: str, timeout_s: float) -> dict: ...
    def copy_in(self, inside: str, dst: Path) -> None: ...
    def copy_out(self, dst: Path) -> None: ...
    def cleanup(self) -> None: ...
    def own(self, path: Path) -> None: ...                    # lineage 4+ (gpu_train): a spool dir Jane writes to
    def put_back(self, src: Path, rel: str) -> None: ...      # lineage 4+ (gpu_train): driver output -> workspace
    def stop(self, proc) -> None:
        SB.stop(proc)

    def agent_again(self, cmd: list[str], **kw) -> subprocess.Popen:   # night.resume_once only: the resumed part
        return self.agent(cmd, **kw)


class BwrapIsolation(Isolation):
    def __init__(self, rt: Path, network: bool = True, test_cmd: list[str] | None = None):
        self.rt = Path(rt)
        self.network = network
        self.test_cmd = test_cmd
        self.relay: SB.GatewayRelay | None = None

    def prepare(self, night_dir: Path) -> None:
        SB.ensure_bwrap()
        self.uid, self.gid = SB.ensure_jane()
        self.dir = night_dir
        self.work, self.home, self.spool = night_dir / "work", night_dir / "home", night_dir / "spool"
        for d in (self.work, self.home, self.spool / "req", self.spool / "resp", night_dir / "gw"):
            d.mkdir(parents=True, exist_ok=True)
        os.chmod(night_dir, 0o755)
        (self.work / ".rehearse").mkdir(exist_ok=True)  # mount point of the spool

    def handover(self) -> None:
        """Workspace and home become Jane's (the driver built them as itself)."""
        SB.chown_tree(self.work)
        SB.chown_tree(self.home)
        SB.chown_tree(self.spool / "req")
        subprocess.run(["sudo", "-n", "chmod", "700", str(self.home)], check=True, timeout=30)
        self.sandbox = SB.Sandbox(rt=self.rt, work=self.work, home=self.home, uid=self.uid, gid=self.gid,
                                  gw_dir=self.dir / "gw", rw=[(self.spool, self.spool_inside), *self.extra_rw],
                                  ro=list(self.extra_ro), env=dict(self.extra_env), slice=self.extra_slice)

    def install_key(self, key: str, model_cost: dict) -> None:
        cfg = self.home / ".phi" / "agent"
        subprocess.run(["sudo", "-n", "mkdir", "-p", str(cfg), str(self.home / ".phi" / "sessions")], check=True, timeout=30)
        models = {"providers": {"lab": {"name": "Lab gateway", "baseUrl": f"https://{SB.GATEWAY_HOST}",
                                        "api": "anthropic-messages", "apiKey": f"!cat {SB.S_HOME}/.phi/gateway.key",
                                        "models": [{"id": MODEL, "name": "Claude Opus 5.5", "reasoning": True,
                                                    "input": ["text", "image"], "contextWindow": 1000000,
                                                    "maxTokens": 64000, "cost": model_cost}]}}}
        settings = {"quietStartup": True}
        for path, text in ((self.home / ".phi" / "gateway.key", key.strip() + "\n"),
                           (cfg / "models.json", json.dumps(models, indent=1) + "\n"),
                           (cfg / "settings.json", json.dumps(settings) + "\n")):
            subprocess.run(["sudo", "-n", "tee", str(path)], input=text, text=True, stdout=subprocess.DEVNULL,
                           check=True, timeout=30)
            subprocess.run(["sudo", "-n", "chmod", "600", str(path)], check=True, timeout=30)
        SB.chown_tree(self.home)

    def agent(self, cmd, *, timeout_s, stdout, stderr, env, stdin_file=None):
        if self.network:
            self.relay = SB.GatewayRelay(self.dir / "gw").start()
        if stdin_file is None:
            return self.sandbox.run(cmd, timeout_s=timeout_s, network=self.network, env=env, stdout=stdout, stderr=stderr)
        # D94: the task prompt on stdin (sudo, timeout, bwrap and launch.sh's exec all pass it through)
        with open(stdin_file, "rb") as fin:
            if "stdin" in inspect.signature(self.sandbox.run).parameters:
                return self.sandbox.run(cmd, timeout_s=timeout_s, network=self.network, env=env, stdout=stdout,
                                        stderr=stderr, stdin=fin)
            self.sandbox.write_identity()   # a pre-D94 night.sandbox in this process: Sandbox.run's steps, stdin added
            return subprocess.Popen(self.sandbox.argv(cmd, network=self.network, timeout_s=timeout_s, env=env),
                                    stdin=fin, stdout=stdout, stderr=stderr, start_new_session=True)

    def agent_again(self, cmd, *, timeout_s, stdout, stderr, env, stdin_file=None):
        """night.resume_once only: agent() for the resumed part. The first part's gateway relay is still open (cleanup
        closes it), so no second one; the sandbox runs exactly as in agent()."""
        if self.network and self.relay is None:
            self.relay = SB.GatewayRelay(self.dir / "gw").start()
        if stdin_file is None:
            return self.sandbox.run(cmd, timeout_s=timeout_s, network=self.network, env=env, stdout=stdout, stderr=stderr)
        with open(stdin_file, "rb") as fin:
            return self.sandbox.run(cmd, timeout_s=timeout_s, network=self.network, env=env, stdout=stdout,
                                    stderr=stderr, stdin=fin)

    def run_tests(self, pkg: Path, test: str, module: str, timeout_s: float) -> dict:
        tdir = self.dir / "unit"
        if tdir.exists():
            shutil.rmtree(tdir)
        shutil.copytree(pkg, tdir, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        subprocess.run(["chmod", "-R", "a+rX", str(tdir)], check=True, timeout=60)
        sb = SB.Sandbox(rt=self.rt, work=self.work, home=self.home, uid=self.uid, gid=self.gid, ro=[(tdir, "/pkg")])
        env = {"PYTHONPATH": f"/pkg:{SB.S_LAB}:{SB.S_LAB}/robots:{SB.S_LAB}/vendor"}
        smoke = (f"import importlib, types; m = importlib.import_module('library.{module}'); "
                 f"lib = m.make(types.SimpleNamespace(ccfg={{}}, stask=None, bench=None, task='P4a', cfg={{}})); "
                 f"assert getattr(lib, 'version', None) == '{module}', getattr(lib, 'version', None); print('make ok')")
        cmd = self.test_cmd or ["python3", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"/pkg/library/{test}"]
        script = f"cd /tmp && python3 -c \"{smoke}\" && {' '.join(cmd)}"
        r = sb.call(["/bin/bash", "-c", script], timeout_s=timeout_s, network=False, env=env, cwd="/tmp")
        return {"ok": r.returncode == 0, "rc": r.returncode, "out": (r.stdout + r.stderr)[-6000:]}

    def copy_in(self, inside: str, dst: Path) -> None:
        rel = os.path.relpath(inside, self.work_inside)
        if rel.startswith(".."):
            raise OSError("outside the workspace")
        SB.sudo_copy_out(self.work / rel, dst)

    def copy_out(self, dst: Path) -> None:
        SB.sudo_copy_out(self.work, dst)

    def own(self, path: Path) -> None:
        SB.chown_tree(path)

    def put_back(self, src: Path, rel: str) -> None:
        """Copy a driver-staged file or dir (world-readable) to <workspace>/<rel>, replacing it, AS JANE: whatever links
        she left in the way can only lead where her own uid may write."""
        if rel.startswith("/") or ".." in Path(rel).parts:
            raise OSError(f"put_back: {rel} is outside the workspace")
        dst = self.work / rel
        u = ["sudo", "-n", "-u", SB.JANE, "--"]
        subprocess.run([*u, "rm", "-rf", "--", str(dst)], check=True, timeout=120, stdin=subprocess.DEVNULL,
                       capture_output=True)
        subprocess.run([*u, "mkdir", "-p", "--", str(dst.parent)], check=True, timeout=60, stdin=subprocess.DEVNULL,
                       capture_output=True)
        subprocess.run([*u, "cp", "-r", "--no-preserve=mode,ownership", "--", str(src), str(dst)], check=True,
                       timeout=600, stdin=subprocess.DEVNULL, capture_output=True)

    def session_files(self, dst: Path) -> None:
        src = self.home / ".phi" / "sessions"
        try:
            SB.sudo_copy_out(src, dst)
        except subprocess.SubprocessError:
            pass

    def cleanup(self) -> None:
        """Idempotent: close the gateway relay and remove the gateway key (also on a failed night)."""
        if self.relay is not None:
            self.relay.close()
            self.relay = None
        key = getattr(self, "home", None)
        if key is not None:
            subprocess.run(["sudo", "-n", "rm", "-f", str(key / ".phi" / "gateway.key")], timeout=30,
                           capture_output=True, stdin=subprocess.DEVNULL)


class LocalIsolation(Isolation):
    """No sandbox, no other user: the offline tests (a fake agent) and the single-machine demo (JH_NIGHT_ISOLATION=
    local, local_night below). The agent runs as the calling user in the night's workspace (cwd), `timeout`-bounded,
    with <work>/bin first on PATH. `lab` (the demo: the lab tree the library imports) also puts <work>/lib and the
    lab's paths on the agent's PYTHONPATH and the code gate's, as the sandbox does (/work/lib:/opt/lab:...)."""

    def __init__(self, test_cmd: list[str] | None = None, lab: str | Path | None = None):
        self.test_cmd = test_cmd
        self.lab = Path(lab) if lab else None

    def lab_path(self) -> list[str]:
        if self.lab is None:
            return []
        return [str(self.lab), str(self.lab / "robots"), str(self.lab / "vendor")]

    def prepare(self, night_dir: Path) -> None:
        self.dir = night_dir
        self.work, self.home, self.spool = night_dir / "work", night_dir / "home", night_dir / "spool"
        for d in (self.work, self.home, self.spool / "req", self.spool / "resp"):
            d.mkdir(parents=True, exist_ok=True)
        self.work_inside = str(self.work)
        self.spool_inside = str(self.spool)

    def handover(self) -> None:
        pass

    def agent(self, cmd, *, timeout_s, stdout, stderr, env, stdin_file=None):
        e = {**os.environ, **dict(self.extra_env), **env, "REHEARSE_SPOOL": str(self.spool),
             "REHEARSE_WORK": str(self.work), "NIGHT_WORK": str(self.work), "NIGHT_HOME": str(self.home)}
        e.pop("PI_SUBAGENT_CONTROL", None)   # D94: with it set, phi --mode json reads stdin as a control channel
        e["PATH"] = os.pathsep.join([str(self.work / "bin"), str(Path(sys.executable).parent), e.get("PATH", "")])
        e["JANE_AGENT_DEADLINE"] = f"{time.time() + max(1.0, float(timeout_s) - 30):.0f}"   # winds down before timeout
        if self.lab is not None:
            e["PYTHONPATH"] = os.pathsep.join([str(self.work / "lib"), *self.lab_path()])
        fin = open(stdin_file, "rb") if stdin_file is not None else subprocess.DEVNULL
        try:
            return subprocess.Popen(["timeout", "--kill-after=10", str(int(timeout_s)), *cmd], cwd=self.work, env=e,
                                    stdin=fin, stdout=stdout, stderr=stderr, start_new_session=True)
        finally:
            if stdin_file is not None:
                fin.close()

    def run_tests(self, pkg: Path, test: str, module: str, timeout_s: float) -> dict:
        cmd = self.test_cmd or [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"library/{test}"]
        smoke = [sys.executable, "-c", f"import importlib, types; m = importlib.import_module('library.{module}'); "
                 f"lib = m.make(types.SimpleNamespace(ccfg={{}}, stask=None, bench=None, task='P4a', cfg={{}})); "
                 f"assert lib.version == '{module}'"]
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(pkg), *self.lab_path()]), "PYTHONDONTWRITEBYTECODE": "1"}
        out, rc = "", 0
        for c in (smoke, [x.replace("{test}", test) for x in cmd]):
            r = subprocess.run(c, cwd=pkg, env=env, capture_output=True, text=True, timeout=timeout_s)
            out += r.stdout + r.stderr
            rc = r.returncode
            if rc:
                break
        return {"ok": rc == 0, "rc": rc, "out": out[-6000:]}

    def copy_in(self, inside: str, dst: Path) -> None:
        src = Path(inside)
        if not str(src.resolve()).startswith(str(self.work.resolve())):
            raise OSError("outside the workspace")
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst, symlinks=True)

    def copy_out(self, dst: Path) -> None:
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(self.work, dst, symlinks=True)

    def own(self, path: Path) -> None:
        pass

    def put_back(self, src: Path, rel: str) -> None:
        if rel.startswith("/") or ".." in Path(rel).parts:
            raise OSError(f"put_back: {rel} is outside the workspace")
        dst = self.work / rel
        if dst.is_symlink() or dst.is_file():
            dst.unlink()
        elif dst.is_dir():
            shutil.rmtree(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        (shutil.copytree if Path(src).is_dir() else shutil.copyfile)(src, dst)

    def session_files(self, dst: Path) -> None:
        pass

    def cleanup(self) -> None:
        pass


# ---------------------------------------------------------------------------------------------------- harness
def harness_file(harness_dir: Path | None, rel: str) -> Path:
    for base in [harness_dir, (harness_dir / "jane") if harness_dir else None, REPO / "jane"]:
        if base is not None and (Path(base) / rel).is_file():
            return Path(base) / rel
    raise FileNotFoundError(rel)


def _strip_frontmatter(text: str) -> str:
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end > 0:
            return text[end + 5:].lstrip()
    return text


def harness_texts(harness_dir: Path | None) -> dict:
    """The candidate's Jane-facing files, each linted with its own allow-list (fail closed: VeilError)."""
    out = {}
    for rel in ("AGENT.md", "skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md", "skills/crystallizer/recipe.json",
                "settings.json"):
        try:
            p = harness_file(harness_dir, rel)
        except FileNotFoundError:
            if rel in ("AGENT.md", "skills/crystallizer/SKILL.md"):
                raise
            continue
        text = p.read_text()
        h = lint(text, where=rel, allow_prefix=f"jane/{rel}")
        if h:
            raise VeilError(f"veil: the candidate's {rel} uses forbidden words: "
                            + ", ".join(sorted({x.word.lower() for x in h}))[:200])
        out[rel] = text
    return out


def flat(d, prefix="") -> list[tuple[str, object]]:
    out = []
    for k, v in (d or {}).items():
        if isinstance(v, dict):
            out += flat(v, f"{prefix}{k}.")
        else:
            out.append((f"{prefix}{k}", v))
    return out


def night_rule(rule: dict | None) -> dict | None:
    """The exam's `night` key (lineage 3+, D34): {"rerun_discordant": R, "ship_floor": F}, optionally "hard_cap": true
    (D42: the night's wall cap is hard and includes in-flight rehearsals) and "defer_gate": {"ratio": r, "slack": s}
    (D43: the deciding rehearsal's new library may not hand on more than old x r + s answers per shift). None or {}
    (lineages 1-2): the old rule (one pass, wins - losses >= the recipe's floor, itself >= 0, the soft cap).
    "cap_min": M (lineage 13+, Amendment 13): the night's wall cap for every arm in place of the recipe's night_max_min
    (night_cap_min); absent: the recipe's, as before. With resume_once, its min_left_min must be < M."""
    if not rule:
        return None
    bad = sorted(set(rule) - {"rerun_discordant", "ship_floor", "hard_cap", "defer_gate", "tz", "gpu_train", "library",
                              "rehearsal_backend", "vlm_refresh", "frames_extra", "local_end", "ship_style",
                              "resume_once", "clock_lines", "cap_min"})
    gpu = lib = vr = fx = ro = None
    cap = check_cap_key(rule["cap_min"]) if "cap_min" in rule else None   # lineage 13+ (Amendment 13): night_cap_min
    if "resume_once" in rule:   # lineage 11+ (ruling Nov 24 23:15Z): the driver resumes an early night once (night.resume)
        from night import resume as RS
        try:
            ro = RS.check_key(rule["resume_once"])
        except ValueError as e:
            raise ValueError(f"exam {e}") from e
        if cap is not None and ro["min_left_min"] >= cap:   # a resume could never fire inside the night
            raise ValueError(f"exam night.resume_once.min_left_min {ro['min_left_min']}: want < night.cap_min {cap}")
    if "frames_extra" in rule:   # lineage 4+ (D68): frames from other lab stations in the workspace (night.framesextra)
        from night import framesextra as FX
        try:
            fx = FX.check_key(rule["frames_extra"])
        except ValueError as e:
            raise ValueError(f"exam {e}") from e
    if "rehearsal_backend" in rule:   # lineage 4+ (mj-sense): validated here, read by the lane side only
        from stage import rehearsalroute as RR   # (stage/round.py); never in the returned rule, so no night surface
        try:                                     # can carry the backend's name
            RR.check(rule)
        except ValueError as e:
            raise ValueError(f"exam night: {e}") from e
    if "vlm_refresh" in rule:   # lineage 4+ (D67): the look model's night refresh (night.lookrefresh, vlm/night.py)
        from vlm import night as VN
        try:
            vr = VN.check_key(rule["vlm_refresh"])
        except ValueError as e:
            raise ValueError(f"exam night: {e}") from e
        if "gpu_train" not in rule:
            raise ValueError("exam night: vlm_refresh needs gpu_train (the refresh runs inside the night's GPU budget)")
    if "library" in rule:   # lineage 4+ (D56): Jane's library is Rust (night.jlbuild: toolchain, code gate, layout)
        from night import jlbuild as JL
        try:
            lib = JL.check_key(rule["library"])
        except ValueError as e:
            raise ValueError(f"exam night: {e}") from e
    if "gpu_train" in rule:   # lineage 4+ (D53): GPU training jobs from the night (night.gpu, night.trainset)
        from night import trainset as TS
        try:
            gpu = TS.check_key(rule["gpu_train"])
        except ValueError as e:
            raise ValueError(f"exam night: {e}") from e
    r, f = int(rule.get("rerun_discordant", 0)), int(rule.get("ship_floor", 0))
    hc = rule.get("hard_cap", False)
    dg = rule.get("defer_gate")
    if dg is not None:
        try:
            ok = (isinstance(dg, dict) and set(dg) == {"ratio", "slack"} and 1.0 <= float(dg["ratio"]) <= 10.0
                  and 0.0 <= float(dg["slack"]) <= 50.0)
        except (TypeError, ValueError):
            ok = False
        if not ok:
            bad.append("defer_gate")
    tz = rule.get("tz")
    if tz is not None and not (isinstance(tz, str) and re.fullmatch(r"[A-Za-z]+(/[A-Za-z_+-]+)+", tz)
                               and Path("/usr/share/zoneinfo", tz).is_file()):
        bad.append("tz")
    le = rule.get("local_end")
    if le is not None and not (le is True and tz is not None):   # D73: only meaningful with the night's own zone
        bad.append("local_end")
    ss = rule.get("ship_style")
    if ss is not None and ss != "refuse":   # D110 ruling 5 (lineage 10+): the only value
        bad.append("ship_style")
    cl = rule.get("clock_lines")
    if cl is not None:   # lineage 12+ (overseer 12:45Z Nov 29, night/clock.py): needs the zone, the local end, the hard cap
        from night import clock as CL
        try:
            CL.check_key(cl)
        except ValueError:
            bad.append("clock_lines")
        else:
            if "tz" in bad or tz is None or le is not True or hc is not True:
                bad.append("clock_lines")
    if bad or not 0 <= r <= 6 or not 0 <= f <= 168 or not isinstance(hc, bool):
        raise ValueError(f"exam night: {rule!r} (keys rerun_discordant 0-6, ship_floor 0-168, hard_cap true/false, "
                         f"defer_gate {{ratio 1-10, slack 0-50}}, tz an IANA zone such as America/New_York"
                         + (", clock_lines true with tz, local_end and hard_cap" if "clock_lines" in bad else "") + ")")
    return {"rerun_discordant": r, "ship_floor": f, **({"hard_cap": True} if hc else {}),
            **({"defer_gate": {"ratio": float(dg["ratio"]), "slack": float(dg["slack"])}} if dg is not None else {}),
            **({"tz": tz} if tz is not None else {}), **({"gpu_train": gpu} if gpu is not None else {}),
            **({"library": lib} if lib is not None else {}), **({"vlm_refresh": vr} if vr is not None else {}),
            **({"frames_extra": fx} if fx is not None else {}), **({"local_end": True} if le else {}),
            **({"ship_style": "refuse"} if ss is not None else {}), **({"resume_once": ro} if ro is not None else {}),
            **({"clock_lines": True} if cl is not None else {}), **({"cap_min": cap} if cap is not None else {})}


CAP_KEY_RANGE = (5, 240)   # = the recipe clamp below (and night.remote PICK_CAP_MIN_MAX); a validation, never a limit


def check_cap_key(v) -> int:
    """The exam's night.cap_min (lineage 13+, Amendment 13): an integer number of minutes in 5-240; ValueError else."""
    lo, hi = CAP_KEY_RANGE
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ValueError(f"exam night.cap_min {v!r}: want an integer {lo}-{hi} (minutes)")
    return int(v)


def night_cap_min(recipe: dict | None, rule: dict | None = None) -> int:
    """The night's wall cap in minutes. Exam `night.cap_min` (lineage 13+, Amendment 13: L13 = 150) when present: the
    same cap for every arm, whatever the candidate's recipe says. Absent (every exam before lineage 13): the recipe's
    night_max_min (the seed harness's 120), clamped 5-240, exactly as before. `rule` = the exam's raw `night` key or
    night_rule's normalised one (both carry cap_min unchanged). stage/round.py's basefill sizes its deadline here too."""
    if rule and rule.get("cap_min") is not None:
        return check_cap_key(rule["cap_min"])
    return int(min(240, max(5, float(recipe_value(recipe or {}, "night_max_min")))))


def ship_style(rule: dict | None) -> bool:
    """D110 ruling 5 (exam `night.ship_style: "refuse"`, lineage 10+): a library whose text files carry a vocabulary
    word does not ship; the code gate refuses it at every offer (file and line, never the word), so the night can fix
    it. False (no key, lineages 1-9): the night exactly as before (the hit is only reported)."""
    return (rule or {}).get("ship_style") == "refuse"


def report_allow(text: str, rules: list[tuple[str, str]] | None = None) -> str:
    """D110 ruling 1: the night report with the night-output phrases of veil/allow.txt (prefix `night-output:`, the
    one exemption list the inputs use too) blanked, so the sanctioned name of the rehearsal rig is not reported. No
    such line (allow.txt before lineage 10's veil-scrub.patch): the text unchanged."""
    for prefix, phrase in sorted(allow_rules() if rules is None else rules, key=lambda r: -len(r[1])):
        if prefix == NIGHT_OUTPUT:
            text = re.sub(rf"(?<![A-Za-z]){re.escape(phrase)}(?![A-Za-z])", "", text, flags=re.IGNORECASE)
    return text


NIGHT_OUTPUT = "night-output:"   # the pseudo path of Jane's night report in veil/allow.txt


def vlm_refresh(rule: dict | None) -> dict | None:
    """D67 (lineage 4+): the exam's `night.vlm_refresh` (normalised by vlm/night.py check_key), or None: no
    `refresh-look` tool, the night exactly as before."""
    return (rule or {}).get("vlm_refresh")


def frames_extra(rule: dict | None) -> dict | None:
    """D68 (lineage 4+): the exam's `night.frames_extra` (normalised by night.framesextra.check_key), or None: no
    stations/ folder, the night is exactly as before."""
    return (rule or {}).get("frames_extra")


def night_tz(rule: dict | None) -> dict:
    """Lineage 3+: the night's clock reads the lab's local time (exam `night.tz`), the zone the shift logs are written
    in, so `date` in the workspace agrees with the shift clock. {} (lineages 1-2): the sandbox's UTC, unchanged."""
    tz = (rule or {}).get("tz")
    return {"TZ": tz} if tz else {}


def night_end_text(ends_dt: dt.datetime, rule: dict | None) -> str:
    """The night's end time as the README and task prompt print it. D73 (lineage 4+, exam `night.local_end`): in the
    night's own zone (`night.tz`), the clock `date` shows in the workspace; without the key (lineages 1-3): UTC, as
    before (the Veil leak veil-unprompted found: `date` read 14:29 while the README said "ends at 21:28")."""
    if (rule or {}).get("local_end") and (rule or {}).get("tz"):
        from zoneinfo import ZoneInfo
        return ends_dt.astimezone(ZoneInfo(rule["tz"])).strftime("%H:%M")
    return ends_dt.strftime("%H:%M")


def defer_gate(rule: dict | None) -> dict | None:
    """D43: the exam's `night.defer_gate` ({"ratio", "slack"}), or None (lineages 1-2, and lineage 3 without it)."""
    return (rule or {}).get("defer_gate")


def gpu_train(rule: dict | None) -> dict | None:
    """D53 (lineage 4+): the exam's `night.gpu_train` (normalised by night.trainset.check_key), or None: no `train` tool,
    no GPU jobs, the night exactly as before."""
    return (rule or {}).get("gpu_train")


def exam_file() -> dict:
    """The lineage's exam (JH_EXAM, else pack/exam.json), for the train-only checks of the GPU jobs."""
    p = Path(os.environ.get("JH_EXAM") or REPO / "pack" / "exam.json")
    return json.loads(p.read_text())


def touch_doc() -> dict | None:
    """D99 note 4 (exam `era` >= 2): night/touchdoc.py's README paragraph and reference/touch.md (the wrist force
    reading's API); None for every other exam (lineages 1-8: the night exactly as before)."""
    try:
        exam = exam_file()
    except (OSError, ValueError):
        return None
    from night import touchdoc as TD
    return TD.for_exam(exam)


def dyn_doc() -> dict | None:
    """L13 B9 (Amendment 20 + C8 (i)): night/dyndoc.py's README paragraph and reference/roll-stop.md (the roll-stop
    reflex's public interface) for an exam with a roll-stop dynamics task; None for every other exam (the night
    exactly as before)."""
    try:
        exam = exam_file()
    except (OSError, ValueError):
        return None
    from night import dyndoc as DD
    return DD.for_exam(exam)


def hard_cap(rule: dict | None) -> bool:
    """D42: is the night's wall cap hard (exam `night.hard_cap`)? Lineages 1-2 (no rule) and a rule without it: no."""
    return bool((rule or {}).get("hard_cap"))


def ship_bar(recipe: dict, rule: dict | None = None) -> int:
    """The night's wins - losses bar: the recipe's (a student knob, floor 0), never below the exam's ship_floor."""
    return max(0, int(recipe_value(recipe, "ship.wins_minus_losses_min")), int((rule or {}).get("ship_floor") or 0))


def readme(k: int, n_orders: int, recipe: dict, ends: str, minutes: int, rule: dict | None = None,
           remote: bool = False, start: str | None = None) -> str:
    """The night's README. `start` (night.clock_lines only): the night's start on its clock, HH:MM."""
    nr, mc = int(recipe_value(recipe, "max_rehearsals")), int(recipe_value(recipe, "max_cells"))
    frac = float(recipe_value(recipe, "ship.full_set_frac"))
    need = max(1, math.ceil(frac * min(n_orders, mc)))
    k1 = k + 1
    bar, rep = 0, ""   # lineages 1-2 (rule None): the text as it always was
    cut = ""
    if rule is not None:
        bar = ship_bar(recipe, rule)
        R = int(rule.get("rerun_discordant") or 0)
        if R:
            times = {1: "once", 2: "twice", 3: "three times"}.get(R, f"{R} times")
            rep = (f"\n  When the two libraries come out differently on an order, the rig runs that order {times} more on each"
                   f"\n  library and counts what most of the {R + 1} runs did; the table marks those orders.")
        if hard_cap(rule):   # D42: Jane is told the rule she is held to
            cut = ("\nA rehearsal still running when the night ends is stopped there and does not count; lab ops then goes "
                   "by the last\nrehearsal that finished.")
        dg = defer_gate(rule)
        if dg:   # D43: Jane is told the rule she is held to, in her terms
            fmt = lambda x: f"{x:g}"  # noqa: E731
            cut += (f"\nHanding on: when your fast layer is not sure of a question on a normal shift, the robot hands it on "
                    f"to Jev. The\nrehearsal rig counts those questions for both libraries (the robot does not ask Jev there; "
                    f"it goes with the fast\nlayer's answer) and shows them per order next to wins and losses. Lab ops ships "
                    f"only if, over the runs\nboth libraries finished in that last rehearsal (repeats included), your library "
                    f"was not sure at most\n{fmt(dg['ratio'])} times as often as r{k} plus {fmt(dg['slack'])} per order. "
                    f"A library that leans on Jev for questions r{k} settled\nitself costs every shift a wait for him.")
            # D93: what the count is and how Jane finds the order behind it (the table's per-order column + top 3)
            cut += ("\nThe count is a sum per shift: one order stuck in a recovery loop asks again on every pass and can "
                    "carry the\nwhole mean, and new recovery steps ask the monitor again. The table shows each order's "
                    "count, new and current,\nand the orders that carry most of the difference; check a suspect order "
                    "with `rehearse --orders WO-1234`\nbefore a full rehearsal.")
    # D94 (lineage 3+): `pkill -f <tool>` from Jane's shell ended a night (it can match her own session)
    jobs = ("\nStop a job you started in the background by its pid (`kill %1`, `kill <pid>`), never by a name pattern "
            "(`pkill -f`):\na pattern can match this session too and end your night.") if rule is not None else ""
    mem = ""
    try:   # D92: the cap that applies (the night box's on a remote night); a pre-D92 night.sandbox: its own value
        mm = SB.night_memory_max(remote=remote)
    except TypeError:
        mm = SB.night_memory_max()
    gb = SB.memory_gb(mm or "") if SB.memory_scope() else None
    if gb:   # the night's own memory slice (lineage 3 gen 2 on): Jane is told the limit she works in
        mem = (f"\nMemory: everything you run tonight shares {round(gb, 2):g} GB, this session included, and files under /tmp count "
               f"too (they\nlive in memory). Keep any training small, {round(max(0.5, gb - 0.25), 2):g} GB at most: a process that goes "
               f"over the limit is stopped.")
    end = f"The night ends at {ends} ({minutes} minutes from the start). Every command you run has a timeout."
    if (rule or {}).get("clock_lines"):   # night.clock_lines (lineage 12+): the zone, the start, the tools' clock
        from night import clock as CL
        if not start:
            raise ValueError("night.clock_lines: the README needs the night's start")
        end = CL.readme_end(ends, start, rule["tz"], minutes)
    return f"""# Tonight

Your crystallizer pass over today's shifts. Everything you need is in this folder.

- `shiftlogs/`: today's {n_orders} work orders. `index.md` (one line per order), `digest.md` (decision points grouped
  by the routine's failure text, the answer given and what happened next), `calls.jsonl` (one row per question: who
  answered, `src` l1 = fast layer, l2 = Jev; the answer; `dir` + `log` = the frames; sensors, caption, failure text,
  next attempt, how the order ended), and one folder per order: `order.json`, `shift.log` (the routine's own notes on
  the shift clock), `frames/`.
- `lib/`: your library as the robot runs it today. `lib/library/r{k}.py`, its checks `lib/library/test_r{k}.py`, the
  checker files in `lib/models/`. Write `lib/library/r{k1}.py` and `lib/library/test_r{k1}.py` next to them, and any new
  checker files in `lib/models/`. Inside the package import your own modules relatively (`from .r{k} import ...`); on
  the robot the package is installed under another name. Load model files the way r{k} does
  (`Path(__file__).resolve().parents[1] / "models" / ...`).
- `reference/`: the interfaces your code runs against: `library-api.md`, `checkers.md`, `robot-primitives.md`,
  `perception.md`, `back-off.md`.
- `rehearse` (in `bin/`, on your PATH): the rehearsal rig. `timeout 7200 rehearse --all --wait-min 110` runs `lib/`
  against the robot's current library on the same orders, fast layer alone, and prints wins and losses per order.
  `--orders WO-1234,WO-5678` runs a subset; `rehearse --wait ID` picks up an answer you stopped waiting for.
  Tonight: {nr} rehearsals, up to {mc} orders each.{rep}
- `night-report.md`: write your night report here.

Python: `python3` has numpy, torch, torchvision, PIL, scikit-learn and pytest, and imports the robot's modules
(`learning.novel.crystal`, `learning.novel.judges`, `lab_autonomy.*`) as the robot does. There is no GPU here:
checkers run on the CPU (slower than on the robot). Run your checks with
`timeout 900 python3 -m pytest -q lib/library/test_r{k1}.py`. No network.{mem}

What ships: in the morning lab ops ships the `lib/` your LAST rehearsal ran, only if that rehearsal covered at least
{need} orders, its wins minus losses is at least {bar}, it contains `library/r{k1}.py`, and `test_r{k1}.py` passes.
Otherwise the robot keeps r{k}. Changes you make after your last rehearsal do not ship.{cut}

{end}{jobs}
"""


def system_prompt(h: dict, recipe: dict, brief: str) -> str:
    rec = "\n".join(f"- {k}: {json.dumps(v)}" for k, v in flat(recipe))
    parts = [h["AGENT.md"].strip(), "---", _strip_frontmatter(h["skills/crystallizer/SKILL.md"]).strip(), "---",
             brief.strip(), "## Tonight's settings (your crystallizer recipe)", rec]
    return "\n\n".join(parts) + "\n"


def task_prompt(k: int, ends: str, work: str = SB.S_WORK) -> str:
    """`work` = the isolation's work_inside. The sandbox's /work: the text as always. Anywhere else (LocalIsolation:
    the night dir on the host, a path that would tell where the workspace really is): relative to the agent's working
    directory, which is the workspace."""
    if work == SB.S_WORK:
        return (f"Good evening, Jane. Today's shift logs are in /work/shiftlogs and your library r{k} is in /work/lib "
                f"(read /work/README.md first). Run tonight's crystallizer pass: mine, checkers, library r{k + 1}, "
                f"rehearse, ship or keep, and write your night report to /work/night-report.md. The night ends at {ends}.")
    return (f"Good evening, Jane. Your working directory is tonight's workspace: today's shift logs are in shiftlogs/ "
            f"and your library r{k} is in lib/ (read README.md first). Run tonight's crystallizer pass: mine, checkers, "
            f"library r{k + 1}, rehearse, ship or keep, and write your night report to night-report.md. The night ends "
            f"at {ends}.")


def agent_argv(drv: dict, isolation: Isolation, pdir: Path, prompt: str) -> tuple[list[str], dict]:
    """D94: Jane's command and the agent() keywords that feed it. The system prompt is `--system-prompt <file>` (phi
    reads an existing file's contents: the same text), the task prompt phi's stdin with no message argument (phi -p
    uses piped stdin, trimmed, as the first prompt: the same message; task_prompt has no edge whitespace). An isolation
    from before D94 (no stdin_file) or a prompt phi would trim keeps the task prompt on the argv, as before."""
    inside = isinstance(isolation, BwrapIsolation)
    sp_path = f"{PROMPT_INSIDE}/system-prompt.md" if inside else str(pdir / "system-prompt.md")
    if drv.get("agent_cmd"):   # placeholders: {system_prompt} (the file), {work} (the workspace), {home} (agent home)
        subs = {"{system_prompt}": sp_path, "{work}": str(getattr(isolation, "work_inside", SB.S_WORK)),
                "{home}": SB.S_HOME if inside else str(getattr(isolation, "home", SB.S_HOME))}
        drv = {**drv, "agent_cmd": [subs.get(a, a) for a in drv["agent_cmd"]]}
    cmd = list(drv.get("agent_cmd") or [
        f"{SB.S_PHI}/phi", "-p", "--mode", "json", "--model", f"lab/{MODEL}", "--thinking", THINKING,
        "--no-extensions", "--no-skills", "--no-context-files", "--no-mcp", "--no-prompt-templates", "--no-themes",
        "--tools", TOOLS, "--session-dir", f"{SB.S_HOME}/.phi/sessions", "--system-prompt", sp_path])
    try:
        takes_stdin = "stdin_file" in inspect.signature(isolation.agent).parameters
    except (TypeError, ValueError):
        takes_stdin = False
    if takes_stdin and prompt and prompt == prompt.strip():
        return cmd, {"stdin_file": pdir / "task.md"}
    return cmd + [prompt], {}


# ---------------------------------------------------------------------------------------------------- usage
def phi_usage(stream: Path) -> dict:
    """USD and tokens from phi's JSON event stream (assistant message_end usage, compaction usage)."""
    tot = {"usd": 0.0, "input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "messages": 0, "tool_calls": 0,
           "errors": 0}
    if not stream.exists():
        return tot

    def add(u):
        if not isinstance(u, dict):
            return
        tot["usd"] += float(((u.get("cost") or {}).get("total")) or 0.0)
        for k in ("input", "output", "cacheRead", "cacheWrite"):
            tot[k] += int(u.get(k) or 0)

    with open(stream, "rb") as f:
        for raw in f:
            if b'"message_end"' not in raw and b'"compaction_end"' not in raw and b'"tool_execution_end"' not in raw:
                continue
            try:
                e = json.loads(raw)
            except ValueError:
                continue
            t = e.get("type")
            if t == "message_end" and (e.get("message") or {}).get("role") == "assistant":
                tot["messages"] += 1
                add(e["message"].get("usage"))
                if (e["message"].get("stopReason") or "") == "error":
                    tot["errors"] += 1
            elif t == "compaction_end":
                add(((e.get("result") or {}).get("usage")))
            elif t == "tool_execution_end":
                tot["tool_calls"] += 1
    tot["usd"] = round(tot["usd"], 4)
    return tot


def gateway_key() -> str:
    r = subprocess.run(["phi", "auth", "token"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
    lines = [x.strip() for x in r.stdout.splitlines() if x.strip()]
    if r.returncode or not lines:
        raise RuntimeError("no gateway key from `phi auth token`")
    return lines[-1]


def gateway_cost() -> dict:
    """The gateway's list price for Opus 5.5 from the operator's phi models.json (no key read)."""
    try:
        d = json.loads((Path.home() / ".pi/agent/models.json").read_text())
        for m in d["providers"]["exowatt"]["models"]:
            if m.get("id") == "opus" and m.get("cost"):
                return {k: float(m["cost"][k]) for k in ("input", "output", "cacheRead", "cacheWrite")}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return dict(DEFAULT_COST)


# ---------------------------------------------------------------------------------------------------- the demo night
# The single-machine demo (docs/reference/llm-config.md): JH_NIGHT_ISOLATION=local runs the night under LocalIsolation
# (no sudo, bubblewrap or `jane` user) with an agent picked by JANE_NIGHT_AGENT. Unset: the production night, unchanged.
NIGHT_AGENTS = ("builtin", "pi", "scripted", "phi")
PI_THINKING = ("off", "minimal", "low", "medium", "high", "xhigh", "max")
LINEAGE_DIR = re.compile(r"lineage-\d+")


def demo_night_min(cap_min: int, round_dir: Path) -> int:
    """JH_DEMO_NIGHT_MIN=M: the night's wall cap at most M minutes (>= 1), for the single-machine demo. Refused (raises)
    on a run dir named lineage-N, so a lineage's night is never shortened by it (modelled on JH_REHEARSE_NIGHT_MIN)."""
    v = os.environ.get("JH_DEMO_NIGHT_MIN", "").strip()
    if not v:
        return cap_min
    if any(LINEAGE_DIR.fullmatch(p) for p in Path(round_dir).parts):
        raise ValueError(f"JH_DEMO_NIGHT_MIN is set but {round_dir} is a lineage run: the demo knob never shortens a "
                         "lineage's night (unset it)")
    try:
        m = int(float(v))
    except ValueError:
        raise ValueError(f"JH_DEMO_NIGHT_MIN={v!r}: want a number of minutes") from None
    return max(1, min(int(cap_min), m))


def local_isolation_on(env=None) -> bool:
    return ((os.environ if env is None else env).get("JH_NIGHT_ISOLATION") or "").strip() == "local"


def night_agent_kind(env=None) -> str:
    """JANE_NIGHT_AGENT: builtin | pi | scripted | phi. Unset: phi (the production night) unless JH_NIGHT_ISOLATION=local,
    where it is scripted when JANE_LLM_API=scripted, else builtin."""
    e = os.environ if env is None else env
    v = (e.get("JANE_NIGHT_AGENT") or "").strip().lower()
    if v and v not in NIGHT_AGENTS:
        raise ValueError(f"JANE_NIGHT_AGENT={v!r}: want one of {', '.join(NIGHT_AGENTS)}")
    if v:
        return v
    if not local_isolation_on(e):
        return "phi"
    return "scripted" if (e.get("JANE_LLM_API") or "").strip().lower() == "scripted" else "builtin"


def pi_models(agent_dir: Path, env=None) -> Path:
    """JANE_NIGHT_AGENT=pi: upstream pi's agent dir (PI_CODING_AGENT_DIR) with a models.json whose provider `jane` is
    the JANE_LLM_* endpoint. The key never goes in the file: apiKey is `$<the env var that holds it>` (pi reads it at
    request time) or a dummy for a server that needs none. -> the agent dir."""
    from floor import llm as L  # noqa: PLC0415
    cfg = L.from_env(env)
    if cfg.legacy or cfg.api not in ("openai", "anthropic"):
        raise ValueError("JANE_NIGHT_AGENT=pi needs JANE_LLM_API=openai or anthropic (and JANE_LLM_MODEL)")
    if cfg.problem:
        raise ValueError(f"JANE_NIGHT_AGENT=pi: {cfg.problem}")
    base = cfg.base_url.rstrip("/")
    if cfg.api == "anthropic" and base.endswith("/v1"):   # pi's anthropic-messages appends /v1/messages itself
        base = base[:-3]
    p = cfg.price or (0.0, 0.0, 0.0, 0.0)
    e = os.environ if env is None else env
    ctx = int((e.get("JANE_LLM_CONTEXT") or "200000").strip() or 200000)
    model = {"id": cfg.model, "name": cfg.model, "reasoning": bool(cfg.effort), "input": ["text"],
             "contextWindow": ctx, "maxTokens": int(cfg.max_tokens or L.ANTHROPIC_MAX_TOKENS),
             "cost": {"input": p[0], "output": p[1], "cacheRead": p[2], "cacheWrite": p[3]}}
    models = {"providers": {"jane": {"name": "Jane endpoint", "baseUrl": base,
                                     "api": "openai-completions" if cfg.api == "openai" else "anthropic-messages",
                                     "apiKey": f"${cfg.key_source}" if cfg.key_source else "none",
                                     "models": [model]}}}
    agent_dir = Path(agent_dir)
    agent_dir.mkdir(parents=True, exist_ok=True)
    for name, data in (("models.json", models), ("settings.json", {"quietStartup": True})):
        path = agent_dir / name
        path.write_text(json.dumps(data, indent=1) + "\n")
        os.chmod(path, 0o600)
    return agent_dir


def local_agent_cmd(kind: str, env=None) -> list[str]:
    """The agent_cmd of a local night (agent_argv fills the placeholders)."""
    if kind == "builtin":
        return [sys.executable, str(REPO / "night" / "agent.py"), "--system-prompt", "{system_prompt}", "--work", "{work}"]
    if kind == "scripted":
        return [sys.executable, str(REPO / "night" / "scripted_agent.py"), "--work", "{work}"]
    if kind == "pi":
        from floor import llm as L  # noqa: PLC0415
        e = os.environ if env is None else env
        cfg = L.from_env(env)
        lvl = "off" if not cfg.effort else cfg.effort
        think = ["--thinking", lvl] if lvl in PI_THINKING and (e.get("JANE_LLM_EFFORT") or "").strip() else []
        return [(e.get("JANE_PI_BIN") or "pi").strip(), "-p", "--mode", "json", "--model", f"jane/{cfg.model}", *think,
                "--no-extensions", "--no-skills", "--no-context-files", "--no-prompt-templates", "--no-themes",
                "--tools", TOOLS, "--no-session", "--system-prompt", "{system_prompt}"]
    raise ValueError(f"JANE_NIGHT_AGENT={kind!r} does not run under JH_NIGHT_ISOLATION=local (builtin, pi or scripted)")


def lab_references_root(lab: Path | None) -> Path | None:
    """The lab tree as the night's reference source, only when every file veil.reading.REFS reads is in it."""
    from veil.reading import REFS  # noqa: PLC0415
    if lab is None or not all((Path(lab) / r[1]).is_file() for r in REFS):
        return None
    return Path(lab)


def local_night(floor_root: Path, lab: Path | None = None, env=None) -> tuple[LocalIsolation, dict]:
    """JH_NIGHT_ISOLATION=local: a fresh LocalIsolation (lab paths on PYTHONPATH) and the driver keys for run_night
    (agent_cmd of JANE_NIGHT_AGENT, raw_root = the lab for the references, floor_root). pi also gets its agent dir
    (JANE_PI_AGENT_DIR, else <floor_root>/pi-agent) with a generated models.json."""
    e = os.environ if env is None else env
    kind = night_agent_kind(e)
    test_cmd = None   # the code gate: pytest when this Python has it (as the sandbox), else unittest discover
    if importlib.util.find_spec("pytest") is None:
        test_cmd = [sys.executable, "-m", "unittest", "discover", "-s", "library", "-p", "{test}", "-t", "."]
    iso = LocalIsolation(test_cmd=test_cmd, lab=lab)
    if kind == "pi":
        agent_dir = pi_models(Path((e.get("JANE_PI_AGENT_DIR") or "").strip() or Path(floor_root) / "pi-agent"), e)
        iso.extra_env = (("PI_CODING_AGENT_DIR", str(agent_dir)),)
    raw = lab_references_root(lab)
    drv = {"agent_cmd": local_agent_cmd(kind, e), "floor_root": str(floor_root), "night_agent": kind,
           **({"raw_root": str(raw)} if raw is not None else {})}
    return iso, drv


# ---------------------------------------------------------------------------------------------------- ship rule
def ship_need(n_orders: int, recipe: dict) -> int:
    """The orders the deciding rehearsal must cover: full_set_frac (0.25..1) of the day's jobs, at most max_cells."""
    frac = min(1.0, max(0.25, float(recipe_value(recipe, "ship.full_set_frac"))))
    return max(1, math.ceil(frac * min(n_orders, int(recipe_value(recipe, "max_cells")))))


def ship_check(last, n_orders: int, recipe: dict, k_in: int, rule: dict | None = None,
               need_test: bool = True) -> tuple[bool, str, int | None]:
    """The mechanical part of the ship rule (before the unit checks). -> (ok, reason, new version). `rule` (lineage
    3+): the bar is never below its ship_floor; the last rehearsal's wins / losses are then its majorities.
    `need_test` False (a Rust library, D56): no test_rK.py; the code gate's checks stand in for it."""
    if last is None:
        return False, "no completed rehearsal", None
    sc = last.score or {}
    floor = ship_bar(recipe, rule)
    need = ship_need(n_orders, recipe)
    if len(last.orders) < need:
        return False, f"last rehearsal covered {len(last.orders)} orders, {need} needed", None
    if sc.get("wins", 0) - sc.get("losses", 0) < floor:
        return False, f"last rehearsal wins - losses = {sc.get('wins', 0) - sc.get('losses', 0)} < {floor}", None
    dg = defer_gate(rule)
    if dg:   # D43: the deciding rehearsal's would-defer, new vs old on the same shifts
        d = sc.get("defer") or {}
        if not d.get("pairs"):
            return False, "defer gate: not measured on any shift both libraries ran", None
        if not d.get("ok"):
            return False, (f"defer gate: new {d['new']:.2f}/shift > old {d['old']:.2f} x {dg['ratio']:g} + "
                           f"{dg['slack']:g} = {d['bound']:.2f} ({d['pairs']} paired shifts)"), None
    vs = lib_versions(last.snapshot)
    if not vs or vs[-1] <= k_in:
        return False, f"no new library version above r{k_in} in the rehearsed library", None
    if need_test and not (Path(last.snapshot) / "library" / f"test_r{vs[-1]}.py").exists():
        return False, f"no library/test_r{vs[-1]}.py", vs[-1]
    return True, "ok", vs[-1]


def lint_tree(d: Path, allow=("learning.novel.judges",)) -> dict:
    out = {}
    for p in sorted(Path(d).rglob("*")):
        if not p.is_file() or p.suffix not in (".py", ".md", ".json", ".txt") or "__pycache__" in p.parts:
            continue
        text = p.read_text(errors="replace")
        for a in allow:
            text = text.replace(a, "")
        h = hits(text)
        if h:
            out[str(p.relative_to(d))] = sorted({w.lower() for w in h})
    return out


# ---------------------------------------------------------------------------------------------------- resume once
def _reh(r) -> dict | None:
    """A rehearsal as the resume record shows it."""
    if r is None:
        return None
    return {"n": r.n, "status": r.status, "orders": len(r.orders), "wins": (r.score or {}).get("wins"),
            "losses": (r.score or {}).get("losses"), "sha": r.sha}


def _resume_once(cfg: dict, *, agent_rc, killed: bool, svc, services, isolation, cmd, stdin_kw, prompt, pdir, stdout,
                 stderr, deadline: float, cap_end: float, max_reh: int, ends: str, env: dict, ev, k_in: int,
                 t_start: float, candidate: str):
    """night.resume_once (night/resume.py): read the rule when Jane's session has ended and, when it fires, continue
    the same session ONCE with the fixed message, watched exactly like the first part (the services polled, stopped at
    the same deadline). -> (the night.json `resume` record, the agent's rc, killed at the deadline)."""
    from night import resume as RS

    def poll_all():
        svc.poll()
        for s in services:
            if s is not None:
                s.poll()

    def running() -> int:
        return sum(1 for r in list(svc.done) if r.status == "running")

    while not killed and agent_rc == 0 and running() and time.time() < deadline:   # her last rehearsal first
        poll_all()
        time.sleep(1.0)
    pre, t_end = svc.last_ok(), time.time()
    d = RS.decide(cfg, rc=agent_rc, killed=killed, left_s=cap_end - t_end, used=svc.used(), max_reh=max_reh,
                  last=pre.score if pre is not None else None, running=running())
    rec = {"resumed": False, "why": d["why"], "at_min": round((t_end - t_start) / 60.0, 1), "left_min": d["left_min"],
           "rehearsals_left": d["unused"], "before": _reh(pre), **cfg}
    if not d["fire"]:
        log(f"{candidate}: not resumed ({d['why']})")
        return rec, agent_rc, killed
    text = RS.message(left_min=d["left_min"], ends=ends, unused=d["unused"], last=pre.score if pre is not None else None)
    rcmd, rkw, _ = RS.argv(cmd, stdin_kw, pdir, text, prompt)
    rec.update(resumed=True, first_rc=agent_rc, done_before=len(svc.done),
               message_sha256=hashlib.sha256(text.encode()).hexdigest()[:16])
    ev.emit("note", side="system", actor="night", round=k_in,
            summary=f"night resumed once at {rec['at_min']:g} min: {d['why']}",
            resume={k: rec[k] for k in ("at_min", "left_min", "rehearsals_left", "before", "min_last_wins", "min_left_min")})
    log(f"{candidate}: resumed once at {rec['at_min']:g} min ({d['why']})")
    again = getattr(isolation, "agent_again", None) or isolation.agent
    proc = again(rcmd, timeout_s=max(60.0, deadline - time.time()) + 30, stdout=stdout, stderr=stderr, env=env, **rkw)
    killed2 = False
    while proc.poll() is None:
        poll_all()
        if time.time() > deadline:
            killed2 = True
            isolation.stop(proc)
            break
        time.sleep(1.0)
    poll_all()
    rc2 = proc.returncode if proc.returncode is not None else proc.wait(timeout=60)
    rec.update(resumed_rc=rc2, resumed_killed=killed2, resumed_min=round((time.time() - t_end) / 60.0, 1))
    return rec, rc2, killed2


def _resume_ship(rec: dict, svc, last, decision: tuple, ship_decision) -> tuple:
    """A resumed night's ship decision: the last completed rehearsal decides, as always; but when it does not pass and
    the rehearsal that decided before the resume does (every check, re-run on its own snapshot), that library ships: a
    resume never turns a shipping night into a no-ship night. Records `after` (the resumed part's last rehearsal, cut or
    not) and `fallback`. -> (the deciding rehearsal, ok, why, k_new, tests)."""
    ok, why, k_new, tests = decision
    before = (rec.get("before") or {}).get("n")
    pre = next((r for r in svc.done if before is not None and r.n == before and r.status == "ok"), None)
    later = [r for r in svc.done[rec.get("done_before", len(svc.done)):] if r.status != "refused"]
    rec["after"] = _reh(later[-1]) if later else None
    rec["decided_by"] = _reh(last)
    rec["fallback"] = False
    if not ok and pre is not None and pre is not last:
        pok, pwhy, pk, ptests = ship_decision(pre)
        rec["pre_check"] = pwhy
        if pok:
            rec.update(fallback=True, after_reason=why, decided_by=_reh(pre))
            return pre, pok, pwhy, pk, ptests
    return last, ok, why, k_new, tests


# ---------------------------------------------------------------------------------------------------- the night
def run_night(round_dir, library_in, shift_dirs, harness_dir, settings, rehearse_fn, *, library_out=None,
              events_path=None, candidate=None, driver: dict | None = None, isolation: Isolation | None = None,
              night: int | None = None, rule: dict | None = None) -> dict:
    """One candidate's night (see the module doc). On any failure the sandbox's key and relay are removed and the
    night dir is deleted (unless driver keep_night_dir), then the error propagates (fail closed). `rule` = the
    lineage exam's `night` key (night_rule; None for lineages 1-2)."""
    state: dict = {}
    try:
        return _run_night(round_dir, library_in, shift_dirs, harness_dir, settings, rehearse_fn, library_out=library_out,
                          events_path=events_path, candidate=candidate, driver=driver, isolation=isolation, _state=state,
                          night=night, rule=rule)
    except BaseException as exc:
        if state.get("ev") is not None:  # the console never keeps a dream open
            state["ev"].emit("dream-finished", round=state.get("k_in"), library_sha=state.get("lib_sha_in"),
                             rehearsal_wins=0, rehearsal_losses=0, shipped=False, usd=0.0,
                             wall_s=round(time.time() - state["t0"], 1), error=f"{type(exc).__name__}: {exc}"[:300])
        iso, nd = state.get("isolation"), state.get("night_dir")
        if iso is not None:
            try:
                iso.cleanup()
            except Exception as e:  # noqa: BLE001
                log(f"cleanup after a failed night: {e!r}")
        if state.get("night_slice"):   # D56: a Rust night's own memory slice
            try:
                SB.stop_slice(state["night_slice"])
            except Exception as e:  # noqa: BLE001
                log(f"night slice cleanup after a failure: {e!r}")
        if nd is not None and not (driver or {}).get("keep_night_dir"):
            if getattr(iso, "remote", False):   # JH_NIGHT_REMOTE (night/remote.py): the night box's copy too
                try:
                    iso.remove()
                except Exception as e:  # noqa: BLE001
                    log(f"night box cleanup after a failure: {e!r}")
            try:
                SB.sudo_rm(nd) if isinstance(iso, BwrapIsolation) else shutil.rmtree(nd, ignore_errors=True)
            except Exception as e:  # noqa: BLE001
                log(f"night dir cleanup after a failure: {e!r}")
        raise


def _run_night(round_dir, library_in, shift_dirs, harness_dir, settings, rehearse_fn, *, library_out=None,
               events_path=None, candidate=None, driver: dict | None = None, isolation: Isolation | None = None,
               _state: dict | None = None, night: int | None = None, rule: dict | None = None) -> dict:
    """One candidate's night. `settings` = the candidate's recipe.json (dict). `driver` = operator knobs: floor_root,
    runtime (night.sandbox.RuntimeSources fields), wo_map, train_min, day (YYYY-MM-DD), agent_cmd (tests), network,
    keep_night_dir, lineage."""
    t_start = time.time()
    rule = night_rule(rule)
    hard = hard_cap(rule)
    lib_key = (rule or {}).get("library")   # D56 (lineage 4+): a Rust library; None = the Python library, as before
    if lib_key:
        from night import jlbuild as JL
    round_dir, library_in = Path(round_dir), Path(library_in)
    recipe = dict(settings or {})
    drv = dict(driver or {})
    candidate = candidate or round_dir.name
    ev = Events(Path(events_path) if events_path else None, candidate, night)
    out_dir = round_dir / "night"
    out_dir.mkdir(parents=True, exist_ok=True)
    library_out = Path(library_out) if library_out else out_dir / "library"
    k_in = (lib_versions(library_in) or [0])[-1]
    cap_min = night_cap_min(recipe, rule)
    if (rule or {}).get("cap_min") is not None:   # lineage 13+: the exam's cap; Jane's settings list shows that one
        recipe["night_max_min"] = cap_min
    if os.environ.get("JH_REHEARSE_NIGHT_MIN"):   # scripts/rehearse.py only (D106): refused on a lineage run (raises)
        from stage import rehearsecap as RC  # noqa: PLC0415
        cap_min = RC.night_min(cap_min, round_dir)
    if os.environ.get("JH_DEMO_NIGHT_MIN"):   # the single-machine demo only: refused on a lineage-N run (raises)
        cap_min = demo_night_min(cap_min, round_dir)
    max_reh = int(min(5, max(1, int(recipe_value(recipe, "max_rehearsals")))))
    max_cells = int(min(168, max(1, int(recipe_value(recipe, "max_cells")))))
    lib_sha_in = files_sha(library_in)
    # D42 (exam night.hard_cap): the night's one deadline, for Jane and for every rehearsal job; None = the soft cap
    night_end = t_start + 60 * cap_min if hard else None
    ev.emit("dream-started", round=k_in, library_sha=lib_sha_in, night_max_min=cap_min)
    if _state is not None:
        _state.update(ev=ev, k_in=k_in, lib_sha_in=lib_sha_in, t0=t_start)
    log(f"{candidate}: night starts (r{k_in} {lib_sha_in}, cap {cap_min} min)")

    # ---- the workspace
    floor = Path(drv.get("floor_root") or SB.FLOOR)
    nid = hashlib.sha256(f"{round_dir}|{time.time()}|{os.getpid()}".encode()).hexdigest()[:10]
    night_dir = floor / f"n-{nid}"
    if isolation is None:
        rt = SB.stage_runtime(SB.RuntimeSources.from_settings(drv.get("runtime")), root=floor / "rt", log=log)
        isolation = BwrapIsolation(rt, network=bool(drv.get("network", True)), test_cmd=drv.get("test_cmd"))
        # driver force_local: stage/round.py's devbox fallback after a lost or unreachable night box
        if os.environ.get("JH_NIGHT_REMOTE") == "1" and not drv.get("force_local"):   # sandbox + code gate on a night box
            from night.remote import RemoteIsolation   # docs/operations/remote-nights.md; unset: never imported
            isolation = RemoteIsolation(rt, network=bool(drv.get("network", True)), test_cmd=drv.get("test_cmd"),
                                        cap_min=cap_min)   # how long the night's box placement may stand
        raw_root = rt / "src-raw"
    else:
        raw_root = Path(drv["raw_root"]) if drv.get("raw_root") else None
    isolation.prepare(night_dir)
    if _state is not None:
        _state.update(isolation=isolation, night_dir=night_dir)
    work = isolation.work
    wos = WorkOrderMap(Path(drv.get("wo_map") or (round_dir.parents[1] / "veil" / "work-orders.json")))
    day = dt.date.fromisoformat(drv["day"]) if drv.get("day") else dt.datetime.now(dt.timezone.utc).date()
    # the local night (LocalIsolation): shift-log rows name their frames relative to the agent's working directory,
    # the workspace; in a sandbox, /work as always
    local_ws = getattr(isolation, "work_inside", SB.S_WORK) != SB.S_WORK
    w = VeilWriter(work, allow={"": ["learning.novel.judges"]}, **({"inside": "."} if local_ws else {}))
    shifts = build_shiftlogs(list(shift_dirs), w, wos, day=day,
                             train_min=int(drv.get("train_min", 940100)),
                             reflex_key=exam_reflex_key())   # exam `veil.reflex_key` (lineage 3+, D31); None: dropped
    if not shifts["orders"]:
        raise VeilError("night: no valid train shifts to dream on")
    orders = {o["name"]: _cell(o, round_dir) for o in shifts["orders"]}
    lib_copy = JL.copy_library(library_in, w, "lib") if lib_key else copy_library(library_in, w, "lib")
    refs = write_references(raw_root, w, "reference") if raw_root and raw_root.exists() else {}
    api = work / "reference" / "library-api.md"
    if lib_key and api.is_file():   # D56: the reference Jane reads, for the compiled library (+ the unsure-hold fact)
        w.text("reference/library-api.md", JL.api_reference(api.read_text()))
    if night_end is not None:   # the README's promise is the deadline itself
        ends_dt = dt.datetime.fromtimestamp(night_end, dt.timezone.utc)
    else:
        ends_dt = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=cap_min)
    ends = night_end_text(ends_dt, rule)
    clock = (rule or {}).get("clock_lines")   # night.clock_lines (lineage 12+, night/clock.py); None: as before
    start = None
    if clock:   # the start the README prints: the hard cap's deadline minus the cap (= t_start), on the night's clock
        start = night_end_text(dt.datetime.fromtimestamp(night_end - 60 * cap_min, dt.timezone.utc), rule)
    brief = readme(k_in, len(orders), recipe, ends, cap_min, rule, remote=bool(getattr(isolation, "remote", False)),
                   start=start)
    if lib_key:   # D56: the lib/ bullet, the building paragraph and the ship paragraph for a Rust library
        brief = JL.readme(brief, k_in, lib_key, JL.tests_cap(recipe))
    gpu = gpu_train(rule)
    snap = exam_d = None
    if gpu:   # D53 (lineage 4+): the GPU machine's paragraph, the `train` client, the morning's train-only snapshot
        from night import gpu as GT
        from night import trainset as TS
        brief += GT.readme(gpu, recipe, k_in, rust=bool(lib_key))
    look_ctx = None
    if gpu and vlm_refresh(rule):   # D67: a VLM candidate whose vlm/config.json turns the look model's refresh on
        from night import lookrefresh as LR
        look_ctx = LR.night_context(round_dir, library_in, harness_dir, exam_file(), vlm_refresh(rule), drv, log=log)
        if look_ctx is not None:
            brief += LR.readme(look_ctx["key"], look_ctx["ncfg"])
    fx = frames_extra(rule)
    if fx:   # D68: the stations/ paragraph (the folder itself is written below, before the morning snapshot)
        from night import framesextra as FX
        brief += FX.readme(fx)
    tdoc = touch_doc()
    if tdoc:   # D99 note 4 (exam era >= 2): the wrist force reading's API (reference/touch.md) and its README paragraph
        brief += tdoc["readme"]
        for rel, text in tdoc["reference"].items():
            w.text(rel, text)
    ddoc = dyn_doc()
    if ddoc:   # L13 B9 (exam dynamics block with a roll-stop task): the reflex interface and its README paragraph
        brief += ddoc["readme"]
        for rel, text in ddoc["reference"].items():
            w.text(rel, text)
    w.text("README.md", brief)
    if clock:   # night.clock_lines: the night's deadline (the hard cap's) and zone written into the client
        from night import clock as CL
        w.text("bin/rehearse", CL.client(CLIENT, night_end, rule["tz"]), mode=0o755)
    else:
        w.text("bin/rehearse", CLIENT, mode=0o755)
    if lib_key:
        w.text("bin/lab-check", JL.lab_check_script(lib_key, JL.tests_cap(recipe)), mode=0o755)
    if gpu:
        w.text("bin/train", GT.CLIENT, mode=0o755)
        w.text("bin/diversity.py", GT.DJ.jane_module())   # D60: effective_number, vendi, rebalance (README)
        if look_ctx is not None:
            w.text("bin/refresh-look", LR.CLIENT, mode=0o755)
        exam_d = exam_file()
        snap = TS.snapshot(work / "shiftlogs", shifts["orders"], exam_d)   # LeakError: the night does not run
    if fx:   # D68: frames from other lab stations (data/multiscene's checks re-run; LeakError: the night does not run)
        fx_rec = FX.populate(w, fx, exam_d if exam_d is not None else exam_file())
        (out_dir / "stations.json").write_text(json.dumps({k: v for k, v in fx_rec.items() if k != "files"}, indent=1))
        if snap is not None:
            snap["stations"] = FX.snapshot_entry(fx_rec)
        ev.emit("night-stations", frames=fx_rec["frames"], stations=fx_rec["stations"], rooms=len(fx_rec["rooms"]))
    if gpu:
        (out_dir / "train").mkdir(parents=True, exist_ok=True)
        (out_dir / "train" / "trainset.json").write_text(json.dumps(snap, indent=1))
    h = harness_texts(Path(harness_dir) if harness_dir else None)
    if lib_key and not JL.is_rust_skill(h["skills/crystallizer/SKILL.md"]):
        raise ValueError("night: the exam's night.library is Rust but the candidate's crystallizer SKILL.md is not the Rust "
                         "one (front matter `library: rust`; lineage 4's seed is jane/skills/crystallizer/rust/)")
    hw = VeilWriter(isolation.home, allow={p.replace("jane/", "", 1): [ph] for p, ph in allow_rules()})
    for rel, text in h.items():
        hw.text(rel, text)
    sp = system_prompt(h, recipe, brief)
    check = sp.replace("learning.novel.judges", "")
    for prefix, phrase in allow_rules():
        if "jane/skills/crystallizer/SKILL.md".startswith(prefix):
            check = re.sub(re.escape(phrase), "", check, flags=re.IGNORECASE)
    if hits(check):
        raise VeilError("night: the system prompt would carry forbidden words: " + ", ".join(sorted(set(hits(check))))[:200])
    prompt = task_prompt(k_in, ends, str(getattr(isolation, "work_inside", SB.S_WORK)))
    if hits(prompt):
        raise VeilError("night: the task prompt would carry forbidden words")
    (out_dir / "system-prompt.md").write_text(sp)
    # D94: the brief as files (the same bytes phi got on its argv before), never on Jane's argv
    pdir = night_dir / PROMPT_DIR
    pdir.mkdir(exist_ok=True)
    (pdir / "system-prompt.md").write_bytes(sp.encode())
    (pdir / "task.md").write_bytes(prompt.encode())
    for p, mode in ((pdir, 0o755), (pdir / "system-prompt.md", 0o644), (pdir / "task.md", 0o644)):
        os.chmod(p, mode)
    wsum = w.summary()
    ev.violations("night-workspace", wsum)
    log(f"workspace: {len(orders)} orders, {shifts['rows']} rows, {wsum['files']} files, "
        f"{wsum['n_violations']} redactions")
    rust_rt = None
    if lib_key:   # D56: the staged toolchain (ro at /opt/rust), Jane's build cache (rw at /cache), the gate's log copy
        t_rt = time.time()
        rt_root = floor / "rt"
        rust_rt = Path(drv["rust_rt"]) if drv.get("rust_rt") else JL.find_runtime(lib_key, library_in, rt_root)
        if rust_rt is None:
            rust_rt = JL.stage_runtime(lib_key, library_in, rt_root, log=log,
                                       warm_runner=JL.warm_with(Path(isolation.rt), rt_root / f".jl-warm-{nid}", log=log)
                                       if isinstance(isolation, BwrapIsolation) else None)
        JL.pristine_logs(work / "shiftlogs", night_dir / "replay-logs")
        if isinstance(isolation, BwrapIsolation):   # one memory slice for Jane's sandbox and the code gate's
            isolation.extra_slice = SB.night_slice(nid) if not getattr(isolation, "remote", False) else \
                isolation.night_slice(nid)   # JH_NIGHT_REMOTE: the same slice, on the night box
            if _state is not None:
                _state["night_slice"] = isolation.extra_slice
        warm = rust_rt / "warm" if (rust_rt / "warm").is_dir() else None
        if getattr(isolation, "remote", False):   # JH_NIGHT_REMOTE: made on the night box from its copy of the warm one
            isolation.prepare_cache(night_dir / "cache", warm)
        else:
            JL.prepare_cache(night_dir / "cache", warm)
        isolation.extra_ro = ((rust_rt, JL.S_RUST),)
        isolation.extra_rw = ((night_dir / "cache", JL.S_CACHE),)
        isolation.extra_env = tuple(JL.sandbox_env(lib_key).items()) if isinstance(isolation, BwrapIsolation) else \
            tuple(JL.sandbox_env(lib_key, str(rust_rt), str(night_dir / "cache"), extra_path=str(Path(sys.executable).parent)).items())
        log(f"rust runtime {rust_rt.name}: ready in {time.time() - t_rt:.0f} s (warm cache: {warm is not None})")
    if isinstance(isolation, BwrapIsolation):   # D94: read-only in Jane's sandbox (devbox and night box alike)
        isolation.extra_ro = (*isolation.extra_ro, (pdir, PROMPT_INSIDE))
    isolation.handover()
    if getattr(isolation, "remote", False) and not getattr(isolation, "pushes_prompt", False):
        isolation.host.push_paths([pdir], night_dir, timeout=300, local_sudo=False)   # a pre-D94 night.remote
    if lib_key:
        isolation.own(night_dir / "cache")
    key_ok = True
    if isinstance(isolation, BwrapIsolation) and not drv.get("agent_cmd"):
        try:
            isolation.install_key(gateway_key(), gateway_cost())
        except (RuntimeError, subprocess.SubprocessError, OSError) as e:
            key_ok = False
            log(f"gateway key: {type(e).__name__}")

    # ---- the rehearsal service
    snaps = night_dir / "snaps"
    snaps.mkdir(exist_ok=True)
    events_log = []
    reh_dir = out_dir / "rehearsals"

    def on_event(e):
        events_log.append({"t": round(time.time() - t_start, 1), **e})
        log(f"rehearse: {json.dumps(e)[:300]}")
        # lineage 3+: also on the console's feed (rehearsal-cutoff only arises under the hard cap, D42)
        if rule is not None and e.get("what") in ("rehearsal-finished", "rehearsal-cutoff"):
            ev.emit(e["what"], round=k_in, **{k: v for k, v in e.items() if k != "what"})
        # JH_TIMING_EVENTS=1 (lineage 4+, docs/concepts/observability.md "Generation timing"): the starts too
        elif os.environ.get("JH_TIMING_EVENTS") == "1" and e.get("what") in ("rehearsal-started", "rehearsal-repeats-started"):
            ev.emit(e["what"], round=k_in, **{k: v for k, v in e.items() if k != "what"})

    svc = RehearsalService(spool=isolation.spool, orders=orders, rehearse_fn=rehearse_fn, baseline_pkg=library_in,
                           snap_root=snaps, copy_in=isolation.copy_in, max_rehearsals=max_reh, max_cells=max_cells,
                           work_inside=isolation.work_inside, on_event=on_event)
    if rule is not None:
        svc.rerun_discordant, svc.ship_bar = rule["rerun_discordant"], ship_bar(recipe, rule)
        svc.defer_gate = defer_gate(rule)   # D43: None without the exam key
        # D131: the decided test at the night's end reads the ship rule's orders minimum (ship_check's own `need`)
        svc.ship_need = ship_need(len({(str(c.get("scenario")), int(c.get("seed", -1))) for c in orders.values()}), recipe)
        if hard:   # D42: every rehearsal job of the night (first passes too) ends by the night's deadline
            svc.deadline, svc.hard_cap = night_end, True
        else:
            # repeats count toward the night's rehearsal time: none runs past the night's cap plus the rehearsal wait
            svc.deadline = time.time() + 60 * cap_min + 90 + 60 * float(recipe_value(recipe, "rehearse_wait_max_min"))
    cgate = None
    if lib_key:   # D56: the code gate before every rehearsal (build for the robot, clippy at maximum, tests, the replay)
        cgate = drv.get("code_gate")
        if cgate is None:
            gate_root = night_dir / "gate"

            def gate_cache():   # the night's gate cache from the lab's read-only warm base (G1: again after a refusal)
                if getattr(isolation, "remote", False):   # the night box's one RemoteGate (remote.py gate_box)
                    box_for(0).reset_cache()
                    return
                if (gate_root / "cache").exists() and isinstance(isolation, BwrapIsolation):
                    SB.sudo_rm(gate_root / "cache", timeout=900)   # the build user's files
                gate_root.mkdir(parents=True, exist_ok=True)
                JL.prepare_cache(gate_root / "cache", rust_rt / "warm" if (rust_rt / "warm").is_dir() else None)
                if isinstance(isolation, BwrapIsolation):
                    SB.chown_tree(gate_root / "cache", timeout=900)

            def box_for(n: int):
                if getattr(isolation, "remote", False):   # JH_NIGHT_REMOTE: the gate's sandboxes on the night box
                    return isolation.gate_box(rust_rt, gate_root, night_dir / "replay-logs")
                if not (gate_root / "cache").exists():
                    gate_cache()
                if isinstance(isolation, BwrapIsolation):
                    return JL.BwrapGate(isolation.rt, rust_rt, gate_root / "cache", gate_root / "work",
                                        night_dir / "replay-logs", gate_root / "home", slice=isolation.extra_slice)
                return JL.LocalGate(rust_rt, gate_root / "cache", gate_root / "work", night_dir / "replay-logs")

            def on_gate(e):
                events_log.append({"t": round(time.time() - t_start, 1), **e})
                log(f"code gate: {json.dumps(e, default=str)[:300]}")
                ev.emit("code-gate", round=k_in, **{k: v for k, v in e.items() if k not in ("what", "text")})

            cgate = JL.CodeGate(key=lib_key, box_for=box_for, base=library_in, on_event=on_gate, log=log,
                                tests_max_s=JL.tests_cap(recipe), **({"style": True} if ship_style(rule) else {}),
                                reset=gate_cache)
        svc.code_gate = cgate
    # D132 conditions 1-2 (night/draftscan.py): the draft scan. Off unless the lineage asks (RUN/draft-scan.json or
    # JH_DRAFT_SCAN=1): then every draft is scanned before its rehearsal (after the code gate) and the library to ship
    # before it ships; a hit or a scan that cannot run ends the night unshipped. Off: nothing here runs.
    dscan, dset = None, None
    if drv.get("draft_scan") is not None:   # tests: an injected scanner
        dscan, dset = drv["draft_scan"], {"before_rehearsal": drv.get("draft_scan_before", True) is not False}
    else:
        from night import draftscan as DS
        dset = DS.setting(round_dir.parents[1])
        if dset is not None:
            def on_scan(e):
                events_log.append({"t": round(time.time() - t_start, 1), **e})
                log(f"draft scan: {json.dumps(e, default=str)[:300]}")
                ev.emit("draft-scan", round=k_in, **{k: v for k, v in e.items() if k != "what"})

            dscan = DS.DraftScan(out_dir / "draftscan", on_event=on_scan)
    if dscan is not None and dset["before_rehearsal"]:
        svc.draft_scan = dscan
    scan_stopped = False
    tsvc = None
    gpu_events: list = []
    if gpu:   # D53: the `train` spool; jobs end (box time included) before the night does
        svc.max_mb = float(gpu["max_library_mb"])
        tspool = isolation.spool / "train"
        (tspool / "req").mkdir(parents=True, exist_ok=True)
        isolation.own(tspool / "req")
        runner = drv.get("gpu_runner")
        if runner is None:
            rt_dir = Path(isolation.rt)
            runner = GT.BoxRunner(rt_lab=rt_dir / "lab", rt_key=rt_dir.name, tz=(rule or {}).get("tz"))
        run_name = str(drv.get("lineage") or round_dir.parents[1].name)

        def on_gpu(e):
            gpu_events.append({"t": round(time.time() - t_start, 1), **e})
            log(f"train: {json.dumps(e, default=str)[:300]}")
            if e.get("what") in ("gpu-train-started", "gpu-train-finished", "gpu-train-refused"):
                ev.emit(e["what"], round=k_in, **{k: v for k, v in e.items() if k not in ("what", "trace")})

        tsvc = GT.TrainService(spool=tspool, key=gpu, recipe=recipe, snap=snap, exam=exam_d, isolation=isolation,
                               stage_root=night_dir / "train", out_dir=out_dir / "train", runner=runner,
                               store=GT.CheckpointStore(run_name, candidate, f"n{night or 0}",
                                                        root=Path(drv.get("models_root") or GT.MODELS_ROOT)),
                               deadline=night_end if night_end is not None else t_start + 60 * cap_min,
                               on_event=on_gpu, work_inside=isolation.work_inside)
    lsvc = None
    if look_ctx is not None and tsvc is not None:   # D67: the `look` spool; one refresh a night, in the GPU budget
        lspool = isolation.spool / "look"
        (lspool / "req").mkdir(parents=True, exist_ok=True)
        isolation.own(lspool / "req")

        def on_look(e):
            gpu_events.append({"t": round(time.time() - t_start, 1), **e})
            log(f"look: {json.dumps(e, default=str)[:300]}")
            if e.get("what") in ("look-refresh-started", "look-refresh-finished", "look-refresh-refused"):
                ev.emit(e["what"], round=k_in, **{k: v for k, v in e.items() if k != "what"})

        lsvc = LR.LookRefresh(spool=lspool, key=look_ctx["key"], ncfg=look_ctx["ncfg"], look=look_ctx["look"],
                              root_sha256=look_ctx["root_sha256"], run=look_ctx["run"], day_dirs=list(shift_dirs),
                              exam=exam_d, job_set=look_ctx["job_set"], tsvc=tsvc, isolation=isolation,
                              stage_root=night_dir / "look", out_dir=out_dir / "look", candidate=look_ctx["candidate"],
                              night=f"n{night or 0}", on_event=on_look, cells_run=look_ctx.get("cells_run"),
                              runner=drv.get("look_runner"))

    # ---- Jane
    stream = out_dir / "phi.jsonl"
    errf = out_dir / "agent.stderr.log"
    cmd, stdin_kw = agent_argv(drv, isolation, pdir, prompt)
    agent_rc, killed = None, False
    resume_cfg, resume = (rule or {}).get("resume_once"), None   # night.resume_once (lineage 11+); None: never used
    t_agent = time.time()
    if key_ok:
        wait_min = float(recipe_value(recipe, "rehearse_wait_max_min"))
        with open(stream, "wb") as so, open(errf, "wb") as se:
            agent_s = cap_min * 60 + 30 if night_end is None else max(60.0, night_end - time.time()) + 30
            proc = isolation.agent(cmd, timeout_s=agent_s, stdout=so, stderr=se,
                                   env={"REHEARSE_WAIT_MIN": str(int(wait_min)), **night_tz(rule)}, **stdin_kw)
            deadline = t_agent + cap_min * 60 + 90
            if night_end is not None:   # D42: Jane stops at the night's deadline
                deadline = min(deadline, night_end)
            while proc.poll() is None:
                svc.poll()
                if tsvc is not None:
                    tsvc.poll()
                if lsvc is not None:
                    lsvc.poll()
                if time.time() > deadline:
                    killed = True
                    isolation.stop(proc)
                    break
                if svc.scan_void is not None:   # D132: the draft scan voided the night: it ends here
                    scan_stopped = True
                    isolation.stop(proc)
                    break
                time.sleep(1.0)
            svc.poll()
            if tsvc is not None:
                tsvc.poll()
            if lsvc is not None:
                lsvc.poll()
            agent_rc = proc.returncode if proc.returncode is not None else proc.wait(timeout=60)
            if resume_cfg is not None and svc.scan_void is None:   # night.resume_once: an early end below the bar continues the session once
                resume, agent_rc, killed = _resume_once(
                    resume_cfg, agent_rc=agent_rc, killed=killed, svc=svc, services=(tsvc, lsvc), isolation=isolation,
                    cmd=cmd, stdin_kw=stdin_kw, prompt=prompt, pdir=pdir, stdout=so, stderr=se, deadline=deadline,
                    cap_end=night_end if night_end is not None else t_agent + cap_min * 60, max_reh=max_reh, ends=ends,
                    env={"REHEARSE_WAIT_MIN": str(int(wait_min)), **night_tz(rule)}, ev=ev, k_in=k_in,
                    t_start=t_start, candidate=candidate)
    agent_wall = time.time() - t_agent
    if tsvc is not None:   # D53: no new job after Jane stops; a running one ends (box time included) by the deadline
        tsvc.close()
        tsvc.wait_until(tsvc.deadline + 120)
    if lsvc is not None:   # D67: no new refresh after Jane stops; a running one ends (box time included) by the deadline
        lsvc.close()
        lsvc.wait_until(tsvc.deadline + 120)
    threads_alive = None
    if night_end is not None:
        # D42: a rehearsal still running ends at the night's deadline (its lane jobs stop there, cut cells end invalid,
        # the rehearsal ends "cutoff" and does not count). Wait for it until the deadline + 2 min; a thread still
        # alive then is stopping its lanes (ssh): wait for that too, bounded, so none outlives the night holding lanes.
        svc.wait_until(night_end + 120)
        if svc.alive():
            log(f"{candidate}: {svc.alive()} rehearsal thread(s) still stopping their lanes {time.time() - night_end:.0f} s "
                f"after the night's deadline; waiting up to {ORPHAN_GRACE_S} s more")
            svc.wait_until(time.time() + ORPHAN_GRACE_S)
        threads_alive = svc.alive()
        if threads_alive:
            log(f"{candidate}: {threads_alive} rehearsal thread(s) still alive after the grace (recorded in night.json)")
    else:
        if svc.deadline is not None:   # repeats that start from now on end with the wait below
            svc.deadline = min(svc.deadline, time.time() + 60 * float(recipe_value(recipe, "rehearse_wait_max_min")))
        # a rehearsal still running when the night ended still counts (bounded wait)
        svc.wait(timeout_s=60 * float(recipe_value(recipe, "rehearse_wait_max_min")))
    if isinstance(isolation, BwrapIsolation) and isolation.relay is not None:
        gw_stats = dict(isolation.relay.stats)
    else:
        gw_stats = {}
    isolation.cleanup()
    if lib_key:
        SB.stop_slice(isolation.extra_slice)

    # ---- what Jane left
    ws_copy = out_dir / "workspace"
    isolation.copy_out(ws_copy)
    if hasattr(isolation, "session_files"):
        isolation.session_files(out_dir / "sessions")
    report_p = ws_copy / "night-report.md"
    report = report_p.read_text(errors="replace") if report_p.exists() else ""
    (out_dir / "report.md").write_text(report or "(no night report)\n")
    last = svc.last_ok()
    # the full set is the day's distinct jobs (a repeated day shift is one job; the rehearsal rig runs each job once)
    n_jobs = len({(str(c.get("scenario")), int(c.get("seed", -1))) for c in orders.values()})

    def ship_decision(last):   # the whole ship rule on one rehearsal -> (ok, why, k_new, tests)
        ok, why, k_new = ship_check(last, n_jobs, recipe, k_in, rule, need_test=not lib_key)
        if lib_key:   # D56: the shipped module must be the gate's build of exactly the rehearsed sources
            if ok:
                vok, vwhy = JL.ship_verify(last.snapshot, lib_key)
                if not vok:
                    ok, why = False, vwhy
            runs = getattr(cgate, "runs", None) or []
            if not ok and last is None and runs and not runs[-1].get("ok"):
                r_ = runs[-1]
                why = (f"{why}: the last library offered failed the code checks"
                       f"{' at ' + str(r_.get('failed')) if r_.get('failed') else ''}: {r_.get('text') or r_.get('error')}")[:900]
        if ok and ship_style(rule):   # D110 ruling 5: the gate refused such offers already; this is the backstop
            sl = JL.style_lines(last.snapshot)
            if sl:
                ok, why = False, "the library's text does not follow the lab's house style: " + ", ".join(sl[:8])
        if ok and gpu:   # D53: the library ships to every lane box; its size is capped by the exam
            mb = GT.tree_bytes(last.snapshot) / 1e6
            if mb > float(gpu["max_library_mb"]):
                ok, why = False, f"library {mb:.0f} MB over the {float(gpu['max_library_mb']):g} MB cap"
        if ok and vlm_refresh(rule):   # D67: a library that names a look model ships only if the night's refresh made it
            from night import lookrefresh as LR
            pwhy = LR.pointer_problem(look_ctx["run"] if look_ctx else Path(drv.get("lineage_run") or round_dir.parents[1]),
                                      last.snapshot)
            if pwhy:
                ok, why = False, pwhy
        tests = None
        if ok and not lib_key:
            tests = isolation.run_tests(last.snapshot, f"test_r{k_new}.py", f"r{k_new}",
                                        timeout_s=60 * float(recipe_value(recipe, "unit_check_max_min")))
            if not tests["ok"]:
                ok, why = False, f"test_r{k_new}.py failed in the sandbox (rc {tests['rc']})"
        return ok, why, k_new, tests

    ok, why, k_new, tests = ship_decision(last)
    if resume is not None and resume.get("resumed"):   # night.resume_once: never a no-ship made by the resume
        last, ok, why, k_new, tests = _resume_ship(resume, svc, last, (ok, why, k_new, tests), ship_decision)
    if dscan is not None:   # D132 condition 2: the last point before the library ships (library_out, library_sha_out)
        if svc.scan_void is not None:
            ok, why = False, svc.scan_void["reason"]
        elif ok:
            try:
                s_ = dscan(last.snapshot, "ship")
            except Exception as e:  # noqa: BLE001 - a scan that cannot run is a hit (fail closed)
                s_ = {"ok": False, "reason": f"scan: could not run ({type(e).__name__})"}
            if not s_.get("ok"):
                ok, why = False, str(s_.get("reason") or "scan: hit")[:300]
    final_lib = ws_copy / "lib"
    final_sha = tree_sha(final_lib) if final_lib.is_dir() else None
    if library_out.exists():
        shutil.rmtree(library_out)
    if ok:
        shutil.copytree(last.snapshot, library_out, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    else:
        shutil.copytree(library_in, library_out, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    shipped_ckpts = None
    if gpu and ok:   # D53: every checkpoint the shipped library carries -> the model store, by sha256
        shipped_ckpts = GT.ref_checkpoints(library_out, tsvc.store if tsvc is not None else None,
                                           tsvc.diversity_by_sha() if tsvc is not None else None)
    lib_sha_out = files_sha(library_out)
    lint_lib = lint_tree(last.snapshot) if last is not None and last.snapshot else {}
    if lib_key and last is not None and last.snapshot:
        lint_lib.update(JL.lint_rust(last.snapshot))
    lint_report = sorted({x.lower() for x in hits(report_allow(report))}) if report else []
    if lint_lib or lint_report:
        ev.emit("veil-violation", surface="night-output", rule="vocabulary", where="jane-library+report",
                words=sorted({w_ for v in lint_lib.values() for w_ in v} | set(lint_report))[:20],
                action="reported", n=len(lint_lib) + bool(lint_report))
    usage = phi_usage(stream)
    reh_usd = round(sum((r.score or {}).get("usd", 0.0) for r in svc.done if r.score), 4)
    wall = round(time.time() - t_start, 1)
    sc = (last.score if last else None) or {}
    rehearsals = [{"n": r.n, "id": r.id, "status": r.status, "orders": len(r.orders), "sha": r.sha,
                   "wins": (r.score or {}).get("wins"), "losses": (r.score or {}).get("losses"),
                   "paired": (r.score or {}).get("paired"), "error": r.error,
                   "wall_s": round((r.t1 or time.time()) - r.t0, 1),
                   **({k: (r.score or {}).get(k) for k in REPEAT_KEYS} if rule else {}),
                   **({"defer": (r.score or {}).get("defer")} if defer_gate(rule) else {}),
                   **({"l1_errors": r.score["l1_errors"]} if (r.score or {}).get("l1_errors") else {}),
                   **({"cutoff": r.status == "cutoff", **(r.cut or {})} if hard else {})} for r in svc.done]
    reh_dir.mkdir(parents=True, exist_ok=True)
    for r in svc.done:
        if r.rows is not None:
            (reh_dir / f"rehearsal-{r.n}.json").write_text(json.dumps({"cells": r.cells, "rows": r.rows,
                                                                       "score": r.score}, default=str, indent=1))
    res = {
        "library_out": str(library_out), "shipped": bool(ok), "ship_reason": why, "report": str(out_dir / "report.md"),
        "usd": round(usage["usd"] + reh_usd, 4), "llm_usd": usage["usd"], "rehearsal_usd": reh_usd, "wall_s": wall,
        "agent_wall_s": round(agent_wall, 1), "agent_rc": agent_rc, "agent_killed": killed, "key_ok": key_ok,
        "rehearsal": {"wins": sc.get("wins", 0), "losses": sc.get("losses", 0), "n": len(rehearsals),
                      "orders": len(last.orders) if last else 0, "sha": last.sha if last else None},
        "rehearsals": rehearsals, "library_in": str(library_in), "library_sha_in": lib_sha_in,
        "library_sha_out": lib_sha_out, "version_out": f"r{k_new}" if ok else f"r{k_in}",
        "final_workspace_lib_sha": final_sha, "shipped_is_final": bool(ok and last and final_sha == last.sha),
        "tests": tests, "usage": usage, "gateway": gw_stats, "orders": len(orders), "shift_rows": shifts["rows"],
        "workspace": {"files": wsum["files"], "redactions": wsum["n_violations"], "violations": wsum["violations"][:50],
                      "code_debt": sorted({d["phrase"] for d in wsum["code_debt"]}), "library_copy": lib_copy,
                      "references": refs},
        "lint": {"library": lint_lib, "report": lint_report}, "events": events_log[-200:], "night_dir": str(night_dir),
        "candidate": candidate,
    }
    extra = {}
    if rule is not None:   # lineage 3+: the rule, the bar and the first-pass numbers next to the majorities
        bar = ship_bar(recipe, rule)
        res["rule"] = {**rule, "ship_bar": bar}
        res["rehearsal"].update({k: sc.get(k) for k in REPEAT_KEYS}, ship_floor=bar)
        extra = {"rehearsal_first_pass_wins": sc.get("first_pass_wins"),
                 "rehearsal_first_pass_losses": sc.get("first_pass_losses"), "rehearsal_reran": sc.get("reran"),
                 "rerun_discordant": rule["rerun_discordant"], "ship_floor": bar}
        if defer_gate(rule):   # D43: the deciding rehearsal's would-defer per shift, new vs old, and the bound
            d = sc.get("defer") or {}
            res["rehearsal"]["defer"] = d or None
            extra.update(rehearsal_defer_new=d.get("new"), rehearsal_defer_old=d.get("old"),
                         rehearsal_defer_bound=d.get("bound"), rehearsal_defer_pairs=d.get("pairs"))
    if tsvc is not None:   # D53: every job, its manifest summary, box time and dollars; the GPU dollars join the night's
        gs = tsvc.summary()
        res["gpu_train"] = {**gs, "events": gpu_events[-200:], "shipped_checkpoints": shipped_ckpts}
        res["gpu_usd"] = gs["usd"]
        res["usd"] = round(res["usd"] + gs["usd"], 4)
        extra.update(gpu_usd=gs["usd"], gpu_min=gs["min"], gpu_jobs=gs["jobs_run"],
                     gpu_checkpoints=len(shipped_ckpts or {}))
    if lsvc is not None:   # D67: the refresh (its box dollars are already in the GPU budget's), and what shipped
        ls = lsvc.summary()
        res["look_refresh"] = {**ls, "current": look_ctx["look"]["adapter_sha256"], "how": look_ctx["how"],
                               "shipped_pointer": LR.pointer_of(library_out)}
        last_r = (ls["refreshes"] or [{}])[-1]
        extra.update(look_refreshes=len(ls["refreshes"]), look_usd=ls["usd"],
                     look_kept=bool(((last_r.get("decision") or {}).get("ship"))),
                     look_shipped=res["look_refresh"]["shipped_pointer"] is not None)
    if lib_key:   # D56: every code gate run (which check failed, in the floor's words; step times), the shipped module
        cs = cgate.summary() if hasattr(cgate, "summary") else {"runs": list(getattr(cgate, "runs", []))}
        man = JL.read_manifest(library_out) if ok else None
        res["code"] = {**cs, "runtime": str(rust_rt), "shipped_module": man,
                       "night_slice": getattr(isolation, "extra_slice", None)}
        last_run = (cs.get("runs") or [None])[-1]
        extra.update(code_checks=len(cs.get("runs") or []),
                     code_checks_passed=sum(1 for r_ in cs.get("runs") or [] if r_.get("ok")),
                     code_check_last=(None if not last_run else ("passed" if last_run.get("ok") else
                                                                 last_run.get("failed") or "error")))
    if night_end is not None:   # D42: the deadline, what it cut, and proof that nothing of the night outlived it
        n_cut = sum(1 for r in svc.done if r.status == "cutoff")
        res["hard_cap"] = {"cap_min": cap_min, "deadline": dt.datetime.fromtimestamp(night_end, dt.timezone.utc).isoformat(),
                           "agent_stopped_at_deadline": bool(killed), "rehearsals_cut": n_cut,
                           "rehearsals_running": sum(1 for r in svc.done if r.status == "running"),
                           "threads_alive": threads_alive}
        extra["rehearsals_cut"] = n_cut
    if clock:   # lineage 12+ (keyed to night.clock_lines, the lineage-12 rule): lineages 1-11's night.json as before
        res["timing"] = night_timing(svc, t_start, wall, cap_min, int(rule.get("rerun_discordant") or 0), last)
    if getattr(isolation, "remote", False):   # JH_NIGHT_REMOTE: the box, its memory peak, the mirror's numbers
        res["remote"] = isolation.summary()
    if dscan is not None:   # D132: every draft scan of the night, the void (if any), whether it stopped Jane
        res["draft_scan"] = {**dset, "runs": list(getattr(dscan, "runs", []) or []), "void": svc.scan_void,
                             "stopped_agent": scan_stopped,
                             "rehearsals": {r.n: r.scan for r in svc.done if r.scan is not None}}
        extra["draft_scan_void"] = svc.scan_void is not None
    if resume is not None:   # night.resume_once: resumed or not (why), at which minute, the W-L before and after
        res["resume"] = resume
        extra["resumed"] = bool(resume.get("resumed"))
    (out_dir / "night.json").write_text(json.dumps(res, indent=1, default=str))
    ev.emit("dream-finished", round=k_in, library_sha=lib_sha_out, rehearsal_wins=res["rehearsal"]["wins"],
            rehearsal_losses=res["rehearsal"]["losses"], shipped=res["shipped"], usd=res["usd"], wall_s=wall,
            llm_usd=usage["usd"], rehearsals=len(rehearsals), reason=why, **extra)
    log(f"{candidate}: night done in {wall:.0f} s: shipped={ok} ({why}), usd {res['usd']}")
    if not drv.get("keep_night_dir"):
        if getattr(isolation, "remote", False):   # JH_NIGHT_REMOTE: the night box's copy of the night dir
            isolation.remove()
        try:
            if isinstance(isolation, BwrapIsolation):
                SB.sudo_rm(night_dir)
            else:
                shutil.rmtree(night_dir, ignore_errors=True)
        except (SB.SandboxError, subprocess.SubprocessError, OSError) as e:
            log(f"night dir cleanup: {e!r}")
    return res


def night_timing(svc, t_start: float, wall_s: float, cap_min: int, rerun: int, last) -> dict:
    """night.json `timing` (jh-l12-basefill, overseer 18:00Z item C; the record only, never in Jane's workspace, a
    response or status.json): when the night finished and, per rehearsal, when it was asked, when its first pass
    started and came back, when its repeat stage came back and when it ended, all in minutes from the night's start
    (the hard cap's clock), with its first-pass and repeat counts (spool.rehearsal_progress: done / cut / skipped).
    jh-l12-reclaimflag (overseer ruling 18:32Z Nov 29): also the night's start (UTC, `started_at`) and per rehearsal its
    discordant orders (spool.discordant_record), so scripts/night_timing.py can match lane losses to the night's window
    and list the orders a reclaim reduced. Record only, as above."""
    from night.spool import discordant_record, rehearsal_progress

    def m(t):
        return None if t is None else round((float(t) - t_start) / 60.0, 1)
    rows = []
    for r in svc.done:
        if r.status == "refused":
            rows.append({"n": r.n, "status": r.status})
            continue
        rows.append({"n": r.n, "status": r.status, "decided_at_cap": (r.score or {}).get("decided_at_cap"),
                     "asked_min": m(r.t0), "first_pass_started_min": m(r.pass_t0), "first_pass_done_min": m(r.pass_t1),
                     "repeats_done_min": m(r.repeats_t1), "ended_min": m(r.t1), **rehearsal_progress(r, rerun),
                     "discordant": discordant_record(r, rerun)})
    ran = [x for x in rows if x["status"] != "refused"]
    started = dt.datetime.fromtimestamp(float(t_start), dt.timezone.utc).isoformat(timespec="seconds")
    return {"started_at": started, "finish_min": round(float(wall_s) / 60.0, 1), "cap_min": cap_min,
            "deciding_rehearsal": last.n if last is not None else None,
            "first_pass_cut": sum(x["first_pass"]["cut"] for x in ran),
            "repeat_cells_cut": sum(x["repeats"]["cut"] for x in ran),
            "repeat_orders_skipped": sum(x["repeats"]["skipped_orders"] for x in ran), "rehearsals": rows}


def _cell(order: dict, round_dir: Path) -> dict:
    """The day's cell for a work order {scenario, seed, rep}; rep from the order's spec or the day's arm rows."""
    c = dict(order["cell"])
    if c.get("rep") is None:
        arms = round_dir / "arms" / "day.json"
        rep = None
        if arms.exists():
            try:
                for r in json.loads(arms.read_text()):
                    if str(r.get("scenario")) == c["scenario"] and int(r.get("seed", -1)) == int(c["seed"]):
                        rep = r.get("rep")
                        break
            except (ValueError, TypeError):
                rep = None
        c["rep"] = rep if rep is not None else 0
    return c
