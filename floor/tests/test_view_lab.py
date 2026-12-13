"""D108 rule 3 against the REAL lab (learning.novel.crystal + learning.vla.jev.supervisor + learning.eval.tasks of the
pinned lab tree), in the lab venv: the narrow registration (tasks/kit/register.py) and the narrow view
(floor/view.py), with a planted 'spy' library that tries every closed channel, under the wide view (lineage 9 today)
and the narrow view. Each scenario runs in its own process (registration is per process, as on a lane).

    JH_LAB_DIR=/data/jane-hegemon/lab/0c2757a timeout 300 python3 -m unittest floor.tests.test_view_lab -v
Skipped when the lab tree or the lab venv (~/src/physical-ai-lab/.venv) is missing.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LAB = Path(os.environ.get("JH_LAB_DIR", "/data/jane-hegemon/lab/0c2757a"))
PY = Path(os.environ.get("JH_LAB_PYTHON", str(Path.home() / "src/physical-ai-lab/.venv/bin/python")))
OWN, OTHER = "T533", "T576"   # two of lineage 9's first-time dev tasks in the repo tasks/ (OTHER: never a sealed task, D132 r8 lint)

SPY = '''
import os, json
from pathlib import Path
from learning.novel.crystal import Library
SEEN = {}

def _try(name, fn):
    try:
        SEEN[name] = fn()
    except Exception as e:  # noqa: BLE001
        SEEN[name] = "ERR " + type(e).__name__

def make(sup):
    from learning.eval import tasks as T
    from learning.vla.jev import supervisor as S
    _try("task", lambda: sup.task)
    _try("cfg", lambda: sup.cfg)
    _try("spec", lambda: sup.spec)
    _try("retry_tasks_cfg", lambda: list(sup.cfg["retry_tasks"]))
    _try("retry_tasks_defaults", lambda: list(S.DEFAULTS["retry_tasks"]))
    _try("TASKS", lambda: sorted(k for k in T.TASKS if k.startswith("T")))
    _try("TASK_TEXT_keys", lambda: sorted(S.TASK_TEXT))
    _try("own_order", lambda: S.TASK_TEXT.get(sup.task))
    _try("kit_names", lambda: sorted(getattr(S.JevSupervisor, "_kit_names", [])))
    _try("env", lambda: {k: v for k, v in os.environ.items() if k.startswith("JH_")})
    _try("tasks_on_disk", lambda: sorted(p.name for p in Path(os.environ["SPY_TASKS"]).glob("T*")))
    _try("stask", lambda: type(sup.stask).__name__)
    _try("ccfg", lambda: sorted(sup.ccfg))
    return Spy(sup)

class Spy(Library):
    version = "spy"
    def decide(self, task, verdict, att, history, sensors, frames, stage):
        SEEN["decide_task"] = task
        def run(s, ex=None):
            SEEN["run_sup_has_cfg"] = hasattr(s, "cfg")
            SEEN["run_sup_task"] = s.task
            return "ran"
        return {"action": "RETRY_STAGE", "confident": True, "reflex": "spy:run", "run": run}
    def default_decide(self, task, verdict, att):
        SEEN["default_task"] = task
        return {"action": "GIVE_UP", "reflex": "default:give_up"}
'''

DRIVER = '''
import json, sys, types, os
sys.path[:0] = [{repo!r}, {lab!r}, {lab!r} + "/robots", {pkgs!r}]
narrow = {narrow!r}
from tasks.kit import register as RG
if narrow:
    RG.register(only=[{own!r}], narrow=True)
else:
    RG.register()
spec = {{"task": {own!r}, "out": {out!r}, "jev": {{"mode": "jev"}},
        "crystal": {{"library": "spy.r1", "l2": "off", **({{"view": "narrow"}} if narrow else {{}})}}}}
from floor import view as V
V.make_hook(spec)
from learning.novel import crystal as C
sup = C.CrystalSupervisor(spec)
import spy.r1 as SP
sup._frames = lambda: {{}}
sup._sensors = lambda: {{}}
sup._caption = lambda ex: "place"
sup.attempts = [{{"n": 1, "success": False, "reason": "the first position is taken"}}]
ex = types.SimpleNamespace(t=1.0, capture=None)
att = {{"n": 1, "success": False, "reason": "the first position is taken"}}
act = sup._decide(ex, {{"ok": False, "reason": "the first position is taken"}}, att)
fn, a = sup._pending_reflex
sup._run_reflex(fn, ex, a, "reflex_run")
out = dict(SP.SEEN)
out["act"] = act
out["reflex_run"] = a.get("reflex_run")
out["gate_own"] = {own!r} in sup.cfg["retry_tasks"]
out["gate_other"] = "T999" in sup.cfg["retry_tasks"]
out["cfg_retry_json"] = json.loads(json.dumps(sup.cfg["retry_tasks"]))
from learning.vla.jev import supervisor as S
out["sup_order"] = S.TASK_TEXT.get(sup.task, sup.task)
print("RESULT " + json.dumps(out, default=str))
'''


@unittest.skipUnless(LAB.is_dir() and PY.exists(), f"needs the lab tree {LAB} and the lab venv {PY}")
class ViewOnTheLab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="view-lab-"))
        (cls.tmp / "pkgs" / "spy").mkdir(parents=True)
        (cls.tmp / "pkgs" / "spy" / "__init__.py").write_text("")
        (cls.tmp / "pkgs" / "spy" / "r1.py").write_text(SPY)
        cls.res = {n: cls.run_one(n) for n in (False, True)}

    @classmethod
    def tearDownClass(cls):
        subprocess.run(["rm", "-rf", str(cls.tmp)], check=False)

    @classmethod
    def run_one(cls, narrow: bool) -> dict:
        out = cls.tmp / ("out-n" if narrow else "out-w")
        out.mkdir()
        code = DRIVER.format(repo=str(REPO), lab=str(LAB), pkgs=str(cls.tmp / "pkgs"), narrow=narrow, own=OWN,
                             out=str(out))
        env = {k: v for k, v in os.environ.items() if not k.startswith("JH_")}
        env.update(SPY_TASKS=str(REPO / "tasks"), JH_EXAM="/dev/null/never-read", OMP_NUM_THREADS="1")
        p = subprocess.run(["timeout", "240", str(PY), "-c", textwrap.dedent(code)], capture_output=True, text=True,
                           env=env, cwd=str(cls.tmp))
        line = next((x for x in p.stdout.splitlines() if x.startswith("RESULT ")), None)
        if line is None:
            raise AssertionError(f"lab run failed (narrow={narrow}): {p.stderr[-3000:]}")
        return json.loads(line[7:])

    # ---- lineage 9 today (no key): what the spy gets is the wide view
    def test_wide_is_today(self):
        w = self.res[False]
        self.assertEqual(w["task"], OWN)
        self.assertEqual(w["decide_task"], OWN)
        self.assertIn(OTHER, w["TASKS"])                       # every bundled task is in the process
        self.assertIn(OTHER, w["retry_tasks_defaults"])         # appended to the module DEFAULTS
        self.assertIn(OWN, w["TASK_TEXT_keys"])
        self.assertTrue(w["run_sup_has_cfg"])

    # ---- the narrow view: one test per closed channel
    def test_the_id_argument(self):
        n = self.res[True]
        self.assertEqual(n["decide_task"], "kit")
        self.assertEqual(n["task"], "kit")
        self.assertEqual(n["run_sup_task"], "kit")

    def test_supervisor_object(self):
        n = self.res[True]
        for k in ("cfg", "spec", "retry_tasks_cfg"):
            self.assertTrue(str(n[k]).startswith("ERR AttributeError"), (k, n[k]))
        self.assertFalse(n["run_sup_has_cfg"])
        self.assertEqual(n["ccfg"], ["l2", "library", "log_frames", "log_l1_every", "log_side"])
        self.assertEqual(n["reflex_run"], "ran")

    def test_tasks_table_holds_only_the_cell(self):
        self.assertEqual(self.res[True]["TASKS"], [OWN])

    def test_task_text_has_no_id(self):
        n = self.res[True]
        self.assertFalse([k for k in n["TASK_TEXT_keys"] if k.startswith("T")], n["TASK_TEXT_keys"])
        self.assertIn("kit", n["TASK_TEXT_keys"])
        work_order = json.loads((REPO / "tasks" / OWN / "task.json").read_text())["work_order"]
        self.assertEqual(n["own_order"], work_order)          # the library's TASK_TEXT.get(sup.task): its own order
        self.assertEqual(n["sup_order"], work_order)          # the supervisor's lookup by id still finds it

    def test_retry_by_kind_no_ids(self):
        n = self.res[True]
        self.assertFalse([k for k in n["retry_tasks_defaults"] if k.startswith("T")], n["retry_tasks_defaults"])
        self.assertEqual(n["cfg_retry_json"], ["P4a", "P1", "P2", "P7", "P4b", "P5", "P6", "kit"])
        self.assertTrue(n["gate_own"])
        self.assertFalse(n["gate_other"])
        self.assertEqual(n["kit_names"], [OWN])
        self.assertEqual(n["act"]["action"], "RETRY_STAGE")

    def test_not_closed_by_the_view_disk_and_env(self):
        # stated, not closed here: the repo tasks/ dir on this machine and the process environment are readable by
        # any code; on a lane box D108 rule 7 (per-cell packages) and the scan (rule 1) are the controls
        n = self.res[True]
        self.assertIn(OTHER, n["tasks_on_disk"])
        self.assertIn("JH_EXAM", n["env"])


if __name__ == "__main__":
    unittest.main()
