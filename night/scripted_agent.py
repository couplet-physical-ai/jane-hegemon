#!/usr/bin/env python3
"""Jane's scripted night (JANE_NIGHT_AGENT=scripted): a deterministic crystallizer, no model, cost 0.

    python3 night/scripted_agent.py --work DIR [--wait-min N]      (night.run.local_agent_cmd; the prompt on stdin
                                                                   is read and ignored)

The same pass the crystallizer skill asks of Jane, done by rule, so the single-machine demo runs the whole night
(workspace, code gate, rehearsal, ship rule, library handover) with no LLM:

1. mine: shiftlogs/calls.jsonl's decision points that the fast layer did not settle (answered by Jev or by Jane in
   realtime) and whose next attempt was done; per failure kind, the answer that worked most often (at least once, and
   at least half the times it was given) is learned. GIVE_UP is never learned.
2. library r{k+1}: lib/library/r{k+1}.py subclasses r{k}'s library class; its decide() keeps r{k}'s answer when that
   is confident and otherwise answers a learned failure kind itself, confidently (the fast layer acts, the call to Jev
   is saved). lib/library/test_r{k+1}.py checks the table and the decide rule without building a robot.
3. rehearse: the real client, bin/rehearse --all --wait-min N (the night's spool; nothing else talks to the rig).
4. report: night-report.md (what was learned, the rehearsal's answer, ship or keep is the night driver's rule).

stdout: phi-format JSON events with zero usage (night.run.phi_usage reads them; the night costs 0).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

DECIDE = ("RETRY_STAGE", "REGRASP", "REPLAN_TO_OBSERVED", "WAIT_CLEAR")   # what may be learned (never GIVE_UP)
HELPERS = ("you", "Jev")                                                  # veil.logs.WHO: not the fast layer
MAX_LEARNED = 12
DEFAULT_WAIT_MIN = 20


def emit(event: dict) -> None:
    sys.stdout.write(json.dumps(event) + "\n")
    sys.stdout.flush()


def log(msg: str) -> None:
    print(f"scripted night: {msg}", file=sys.stderr, flush=True)


def tool(name: str, args: dict, text: str, err: bool = False) -> None:
    """One phi-format tool call (start + end), so the night's event stream reads like an agent's."""
    cid = f"s{tool.n}"
    tool.n += 1
    emit({"type": "tool_execution_start", "toolCallId": cid, "toolName": name, "args": args})
    emit({"type": "tool_execution_end", "toolCallId": cid, "toolName": name,
          "result": {"content": [{"type": "text", "text": text[-4000:]}]}, "isError": err, "durationMs": 0})


tool.n = 0


def turn(text: str) -> None:
    emit({"type": "message_end", "message": {
        "role": "assistant", "content": [{"type": "text", "text": text}], "api": "scripted", "provider": "jane",
        "model": "scripted", "stopReason": "stop", "timestamp": int(time.time() * 1000),
        "usage": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "totalTokens": 0,
                  "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "total": 0}}}})


# ---------------------------------------------------------------------------------------------------- mine
def rows(work: Path) -> list[dict]:
    p = work / "shiftlogs" / "calls.jsonl"
    out = []
    if p.exists():
        for line in p.read_text(errors="replace").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict):
                out.append(r)
    return out


def mine(calls: list[dict]) -> tuple[dict, dict]:
    """-> (learned {failure kind: {"action", "worked", "given"}}, tally {kind: {action: [worked, given]}})."""
    tally: dict = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for r in calls:
        if r.get("kind") != "decide" or r.get("who") not in HELPERS or not r.get("ok") or r.get("replaced_by"):
            continue
        kind, act = str(r.get("failure_kind") or "").strip(), r.get("choice")
        if not kind or kind == "(no reason)" or act not in DECIDE:
            continue
        t = tally[kind][act]
        t[1] += 1
        if (r.get("next_attempt") or {}).get("done"):
            t[0] += 1
    learned = {}
    for kind in sorted(tally):
        best = sorted(tally[kind].items(), key=lambda kv: (-kv[1][0], -kv[1][1], kv[0]))[0]
        act, (worked, given) = best
        if worked >= 1 and 2 * worked >= given:
            learned[kind] = {"action": act, "worked": worked, "given": given}
    if len(learned) > MAX_LEARNED:   # the best-supported kinds
        keep = sorted(learned, key=lambda k: (-learned[k]["worked"], k))[:MAX_LEARNED]
        learned = {k: learned[k] for k in sorted(keep)}
    return learned, {k: dict(v) for k, v in tally.items()}


# ---------------------------------------------------------------------------------------------------- library
def current_version(lib: Path) -> int:
    ks = [int(m.group(1)) for p in lib.glob("r*.py") if (m := re.fullmatch(r"r(\d+)\.py", p.name))]
    if not ks:
        raise SystemExit("no library rK.py in lib/library")
    return max(ks)


LIB = '''"""Round {k1} library: r{k} plus {n} decision answer(s) learned from the shift logs of {day}.

Each entry is a failure kind (the routine's own failure text, lower case, numbers as #) that the fast layer did not
settle on the shift, with the answer that worked when Jev or Jane gave it. decide() keeps r{k}'s answer when it is
confident; otherwise a learned failure kind gets its answer, confidently, so the fast layer acts without asking.
"""
import re

from . import r{k} as _prev

VERSION = "r{k1}"
LEARNED = {learned}


def failure_kind(reason):
    """The routine's failure text the way the shift logs key it: lower case, numbers as #, spaces collapsed."""
    r = re.sub(r"[-+]?\\d+(\\.\\d+)?", "#", str(reason or "").lower())
    return re.sub(r"\\s+", " ", r).strip()


def learned_action(reason):
    """The learned answer for this failure text, or None. The longest matching kind wins."""
    k = failure_kind(reason)
    if not k:
        return None
    hits = [key for key in LEARNED if key and key in k]
    return LEARNED[max(hits, key=len)]["action"] if hits else None


def pick(base, reason):
    """r{k}'s decision (or None) + the failure text -> this library's decision."""
    if isinstance(base, dict) and base.get("confident"):
        return base
    act = learned_action(reason)
    if act is None:
        return base
    return {{"action": act, "confident": True, "reflex": "r{k1}:learned:" + act.lower()}}


def _base_class():
    for v in vars(_prev).values():
        if isinstance(v, type) and getattr(v, "version", None) == "r{k}":
            return v
    raise ImportError("r{k} has no library class with version r{k}")


class R{k1}(_base_class()):
    version = VERSION

    def decide(self, task, verdict, att, history, sensors, frames, stage):
        prev = getattr(super(), "decide", None)
        base = prev(task, verdict, att, history, sensors, frames, stage) if prev is not None else None
        reason = (att or {{}}).get("reason") or (verdict or {{}}).get("reason") or ""
        return pick(base, reason)


def make(sup):
    return R{k1}(sup)
'''

TEST = '''import unittest

from library import r{k1} as L


class Learned(unittest.TestCase):
    def test_version_and_base(self):
        self.assertEqual(L.R{k1}.version, "r{k1}")
        self.assertTrue(hasattr(L, "make"))

    def test_every_learned_kind_is_answered(self):
        for kind, entry in L.LEARNED.items():
            self.assertEqual(L.learned_action("  " + kind.upper() + "  "), entry["action"])
            self.assertNotEqual(entry["action"], "GIVE_UP")

    def test_numbers_are_ignored(self):
        self.assertEqual(L.failure_kind("Missed by 12.5 mm at  3"), "missed by # mm at #")

    def test_confident_answers_are_kept(self):
        base = {{"action": "GIVE_UP", "confident": True, "reflex": "r{k}:x"}}
        for kind in L.LEARNED:
            self.assertIs(L.pick(base, kind), base)
        self.assertIsNone(L.pick(None, "a failure nobody has seen before 42"))

    def test_unsure_answers_are_replaced(self):
        for kind, entry in L.LEARNED.items():
            got = L.pick({{"action": "GIVE_UP", "confident": False}}, kind)
            self.assertEqual((got["action"], got["confident"]), (entry["action"], True))
            got = L.pick(None, kind)
            self.assertEqual(got["action"], entry["action"])


if __name__ == "__main__":
    unittest.main()
'''


def write_library(work: Path, learned: dict, day: str) -> tuple[int, Path, Path]:
    lib = work / "lib" / "library"
    k = current_version(lib)
    body = json.dumps({kind: learned[kind] for kind in sorted(learned)}, indent=4, sort_keys=True)
    src = LIB.format(k=k, k1=k + 1, n=len(learned), day=day, learned=body)
    p, t = lib / f"r{k + 1}.py", lib / f"test_r{k + 1}.py"
    p.write_text(src)
    t.write_text(TEST.format(k=k, k1=k + 1))
    return k, p, t


def run_tests(work: Path, test: Path) -> tuple[int, str]:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    env["PYTHONPATH"] = os.pathsep.join([str(work / "lib")] + [x for x in env.get("PYTHONPATH", "").split(os.pathsep) if x])
    r = subprocess.run([sys.executable, "-m", "unittest", "-q", f"library.{test.stem}"], cwd=work / "lib", env=env,
                       capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    return r.returncode, (r.stdout + r.stderr).strip()


def rehearse(work: Path, wait_min: int) -> tuple[int, str]:
    client = work / "bin" / "rehearse"
    if not client.exists():
        return 2, "no rehearse client in bin/"
    cmd = [sys.executable, str(client), "--all", "--wait-min", str(wait_min)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=wait_min * 60 + 120, stdin=subprocess.DEVNULL,
                           cwd=work)
    except subprocess.TimeoutExpired:
        return 124, "the rehearsal did not answer in time"
    return r.returncode, (r.stdout + r.stderr).strip()


def report(day: str, k: int, learned: dict, tally: dict, n_rows: int, tests: tuple, reh: tuple) -> str:
    lines = [f"# Night report ({day})", "", f"Library r{k} -> r{k + 1}.", "",
             "## What the shift logs showed", "",
             f"{n_rows} logged questions; {sum(sum(v[1] for v in t.values()) for t in tally.values())} decision points "
             f"the fast layer left to Jev or to me, over {len(tally)} failure kind(s).", ""]
    if learned:
        lines += ["## Learned answers", "", "| failure kind | answer | worked / given |", "|---|---|---|"]
        lines += [f"| {kind} | {e['action']} | {e['worked']} / {e['given']} |" for kind, e in sorted(learned.items())]
    else:
        lines += ["No failure kind had an answer that worked often enough to learn; r{0} is r{1} unchanged in "
                  "behaviour.".format(k + 1, k)]
    lines += ["", "## Checks", "", f"test_r{k + 1}: {'pass' if tests[0] == 0 else 'FAIL'}", "", "## Rehearsal", ""]
    lines += ["```", reh[1][-3000:] or "(no answer)", "```", ""]
    lines += ["Ship or keep follows tonight's rule on the rehearsal's wins and losses.", ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", default=os.environ.get("NIGHT_WORK") or ".")
    ap.add_argument("--wait-min", type=int, default=int(os.environ.get("REHEARSE_WAIT_MIN") or DEFAULT_WAIT_MIN))
    ap.add_argument("--no-rehearse", action="store_true", help="skip step 3 (offline checks of the generated library)")
    a = ap.parse_args(argv)
    if not sys.stdin.isatty():
        sys.stdin.read()   # the night's task prompt: the pass is fixed
    work = Path(a.work).resolve()
    emit({"type": "agent_start"})
    calls = rows(work)
    tool("read", {"path": "shiftlogs/calls.jsonl"}, f"{len(calls)} rows")
    learned, tally = mine(calls)
    day = time.strftime("%Y-%m-%d")
    order = work / "shiftlogs" / "index.md"
    if order.exists():
        m = re.search(r"\b(20\d\d-\d\d-\d\d)\b", order.read_text(errors="replace"))
        day = m.group(1) if m else day
    k, lib_p, test_p = write_library(work, learned, day)
    tool("write", {"path": f"lib/library/{lib_p.name}"}, f"{len(learned)} learned answer(s)")
    tool("write", {"path": f"lib/library/{test_p.name}"}, "tests written")
    tests = run_tests(work, test_p)
    tool("bash", {"command": f"python3 -m unittest library.{test_p.stem}"}, tests[1], tests[0] != 0)
    log(f"r{k} -> r{k + 1}: {len(learned)} learned, tests rc={tests[0]}")
    reh = (0, "skipped") if a.no_rehearse else rehearse(work, max(1, a.wait_min))
    tool("bash", {"command": f"rehearse --all --wait-min {a.wait_min}"}, reh[1], reh[0] != 0)
    log(f"rehearse rc={reh[0]}")
    text = report(day, k, learned, tally, len(calls), tests, reh)
    (work / "night-report.md").write_text(text)
    tool("write", {"path": "night-report.md"}, f"{len(text)} characters")
    turn(f"Library r{k + 1} written with {len(learned)} learned answer(s); rehearsed; night report written.")
    emit({"type": "agent_end", "stopped": "stop", "turns": 1, "toolCalls": tool.n})
    return 0


if __name__ == "__main__":
    sys.exit(main())
