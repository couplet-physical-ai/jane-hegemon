"""D99 note 9: the lighting mix of the READY Era-2 tasks (tasks.diversity.lighting_mix) and its use in era2.py plan."""
import json
import subprocess
import sys
from pathlib import Path
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from tasks.diversity import lighting_mix  # noqa: E402

sys.path.insert(0, str(REPO / "scripts"))
import canary_log  # noqa: E402


def rules(mix):
    return sorted((v["rule"], v["family"]) for v in mix["violations"])


def test_rule_a_dim_over_half():
    m = lighting_mix(2, {"1": [("T1", "dim"), ("T2", "bright")], "3": [("T3", "dim"), ("T4", "variable")],
                         "7": [("T5", "dim"), ("T6", "bright")], "8": [("T7", "dim"), ("T8", "dim"), ("T9", "variable")]})
    assert ("A", None) in rules(m)
    a = [v for v in m["violations"] if v["rule"] == "A"][0]
    assert a["tasks"] == ["T1", "T3", "T5", "T7", "T8"] and "5 of 9" in a["message"]


def test_rule_a_exactly_half_passes():
    m = lighting_mix(2, {"1": [("T1", "dim"), ("T2", "bright")]})
    assert m["violations"] == []


def test_rule_b_family_all_dim():
    m = lighting_mix(1, {"7": [("T1", "dim")], "1": [("T2", "normal"), ("T3", "normal"), ("T4", "normal")]})
    assert rules(m) == [("B", "7")]
    assert "T1" in m["violations"][0]["message"]


def test_rule_c_from_step_2_only():
    t = {"3": [("T1", "normal"), ("T2", "dim")]}
    assert lighting_mix(1, t)["violations"] == []
    assert rules(lighting_mix(2, t)) == [("C", "3")]
    assert lighting_mix(3, {"3": [("T1", "variable"), ("T2", "dim")]})["violations"] == []


def test_counts_and_gate_flag():
    m = lighting_mix(1, {"1": [("T1", "dim"), ("T2", "normal")], "8": [("T3", "normal")]})
    assert m["gate"] is False and m["n"] == 3
    assert m["overall"] == {"dim": 1, "normal": 2} and m["per_family"]["1"] == {"dim": 1, "normal": 1}
    assert lighting_mix(2, {})["gate"] is True


def test_cli_step1_report_only_and_step2_gate():
    run = lambda *a: subprocess.run([sys.executable, "-m", "tasks.diversity", "lighting", *a], cwd=REPO,  # noqa: E731
                                    capture_output=True, text=True, timeout=60)
    s1 = run("--step", "1", "--gate", "--json")
    assert s1.returncode == 0 and json.loads(s1.stdout)["gate"] is False
    s2 = run("--step", "2", "--gate", "--json")
    assert s2.returncode == (1 if json.loads(s2.stdout)["violations"] else 0)


def test_plan_step1_reports_never_blocks():
    """`plan --step 1` carries lighting_mix (gate off) and its violations never hold a family or the step."""
    WH.require_withheld("pack/exams/lineage-8.json", "the lineage-8 exam (era2.py plan --step 1 reads it)")
    p = subprocess.run([sys.executable, "scripts/era2.py", "plan", "--step", "1", "--json"], cwd=REPO,
                       capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr
    r = json.loads(p.stdout)
    mix = r["lighting_mix"]
    assert mix["gate"] is False and mix["step"] == 1
    assert not any(h.get("lighting") for h in (r.get("held") or {}).values())
    assert "lighting_refused" not in r


def test_canary_record_windows():
    rec = {"outcome": "fail", "vs_dressed": {
        "windows": [{"dir": "/x/T1/canary/20261123T2150Z/task", "at": "t1", "reality_questions": 5, "probes": 6,
                     "control_reality_questions": 2, "window": "fail"},
                    {"dir": "/x/T1/canary/20261123T2150Z-w2/task", "at": "t2", "reality_questions": 4, "probes": 6,
                     "control_reality_questions": 3, "verdict_v2": True}],
        "pooled": [{"window": "fail"}]}}
    w, pooled, probs = canary_log.record_windows(rec)
    assert probs == [] and pooled == "fail"
    assert [(x["window"], x["task_k"], x["control_k"], x["window_verdict"]) for x in w] == [
        ("20261123T2150Z", 5, 2, "fail"), ("20261123T2150Z-w2", 4, 3, "pass")]
    _w, _p, probs = canary_log.record_windows({"vs_dressed": {"windows": [{"dir": "/x/task"}]}})
    assert probs   # malformed: no counts, no verdict


# The suites run unittest discovery (ci/suite.py, the freeze's gap-suite.sh), which collects TestCase methods only: the
# plain test_* functions above ran under no suite (gap-suite coverage UNRUN at the lineage-12 write, Hegemon Nov 29).
import unittest  # noqa: E402


class LightingMix(unittest.TestCase):
    pass


for _name, _fn in list(globals().items()):
    if _name.startswith("test_") and callable(_fn):
        setattr(LightingMix, _name, (lambda f: lambda self: f())(_fn))
del _name, _fn
