"""scripts/runway.py (burn, runway, the burn alert) and its two callers: scripts/spend.py write() (total.json `runway`,
history rows) and scripts/lineages.py (the LAST.md runway line, the STATUS spend block). Temp dirs only, no AWS.

    timeout 300 python3 -m unittest discover -s scripts/tests
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]


def load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


R = load("runway_under_test", "scripts/runway.py")
S = load("spend_for_runway_test", "scripts/spend.py")
L = load("lineages_for_runway_test", "scripts/lineages.py")

T0 = datetime(2026, 11, 18, 18, 0, tzinfo=timezone.utc).timestamp()   # 1 PM ET


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def row(h: float, fleet: float, llm: float, other: float = 0.0, camp: dict | None = None) -> dict:
    cats = {"gpu_boxes": fleet * 0.8, "cpu_boxes": 0.0, "ebs": fleet * 0.2, "ipv4": 0.0, "jane_nights": llm,
            "jane_realtime": 0.0, "jev": 0.0, "drafter": 0.0, "vlm_train": other, "vlm_infer": 0.0}
    r = {"as_of": iso(T0 + h * 3600), "total": round(fleet + llm + other, 6), "by_category": cats}
    if camp is not None:
        r["by_campaign"] = camp
    return r


def total_of(r: dict, camp: dict | None = None) -> dict:
    return {**r, "by_campaign": {k: {**{c: 0.0 for c in S.CATS}, "total": v} for k, v in (camp or {}).items()},
            "remaining": 0,
            "by_lineage": {}, "burn_usd_per_h": 0.0}


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-runway-"))
        self.out = self.tmp / "spend"
        self.out.mkdir()
        self.hist = self.out / "history.jsonl"
        self.status = self.tmp / "status.json"
        self.status.write_text(json.dumps({"ts": T0, "usd_h_total": 20.44, "boxes": [
            {"campaign": "jh-l1", "state": "running", "usd_h": 2.0}, {"campaign": "jh-l1", "state": "running", "usd_h": 2.0},
            {"campaign": "jh-ft4b", "state": "running", "usd_h": 1.5}, {"campaign": "jh-l1", "state": "stopped", "usd_h": 9}]}))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def history(self, rows):
        self.hist.write_text("".join(json.dumps(r) + "\n" for r in rows) + "{torn\n")


class Burn(Tmp):
    def test_six_and_24_hour_slopes_split_by_kind(self):
        # 30 h of history every 15 min: fleet $38/h, LLM $4/h for the last 6 h; $20/h + $1/h before
        rows = []
        for i in range(0, 121):
            h = -30 + i * 0.25
            f = 20 * min(h, -6) + 38 * max(0, h + 6) + 1000
            ll = 1 * min(h, -6) + 4 * max(0, h + 6) + 200
            rows.append(row(h, f, ll, camp={"jh-l1": f, "llm": ll}))
        self.history(rows[:-1])
        r = R.compute(total_of(rows[-1], rows[-1]["by_campaign"]), self.hist, self.status, 9200.0, 8000.0)
        b6, b24 = r["burn_6h"], r["burn_24h"]
        self.assertEqual((b6["hours"], b6["usd_h"], b6["fleet_usd_h"], b6["llm_usd_h"]), (6.0, 42.0, 38.0, 4.0))
        self.assertEqual(b6["by_campaign_usd_h"], {"jh-l1": 38.0, "llm": 4.0})
        self.assertEqual(b6["by_category_usd_h"], {"ebs": 7.6, "gpu_boxes": 30.4, "jane_nights": 4.0})
        self.assertEqual(b24["hours"], 24.0)
        self.assertAlmostEqual(b24["usd_h"], (6 * 42 + 18 * 21) / 24, places=2)
        self.assertEqual(r["fleet_run_rate"], {"usd_h": 20.44, "as_of": iso(T0),
                                               "by_campaign": {"jh-l1": 4.0, "jh-ft4b": 1.5}})
        total = rows[-1]["total"]
        self.assertEqual(r["hours_to_stop"], round((9200 - total) / 42, 1))
        self.assertEqual(r["hours_to_alert"], round((8000 - total) / 42, 1))
        self.assertEqual(r["stop_eta"], iso(T0 + r["hours_to_stop"] * 3600))

    def test_short_history_has_no_window_and_says_so(self):
        self.history([row(-2, 100, 10)])
        r = R.compute(total_of(row(0, 180, 12)), self.hist, self.status, 9200.0, 8000.0)
        self.assertIsNone(r["burn_6h"])
        self.assertIsNone(r["hours_to_stop"])
        self.assertTrue(R.line(r).startswith("— (under 3 h of spend history)"))
        self.history([row(-4, 100, 10)])    # 4 h of a 6 h window: enough (>= half), over what there is
        r = R.compute(total_of(row(0, 180, 18)), self.hist, self.status, 9200.0, 8000.0)
        self.assertEqual((r["burn_6h"]["hours"], r["burn_6h"]["usd_h"]), (4.0, 22.0))
        self.assertIsNone(r["burn_24h"])

    def test_line_reads_like_the_order(self):
        self.history([row(-6, 1000 - 6 * 38, 176 - 6 * 4)])
        r = R.compute(total_of(row(0, 1000, 176)), self.hist, self.status, 9200.0, 8000.0)
        r["burn_alert"] = {"active": False}
        days = (9200 - 1176) / 42 / 24
        self.assertEqual(R.line(r), f"{days:.1f} days at $42/h (6 h burn; fleet $38/h, LLM $4/h) → hard stop "
                                    f"~{r['stop_eta_et']}; $8,000 alert in {(8000 - 1176) / 42 / 24:.1f} days "
                                    "(fleet run-rate now $20/h)")
        self.assertRegex(r["stop_eta_et"], r"^Nov \d+ \d+ (AM|PM) ET$")

    def test_et_text(self):
        t = datetime(2026, 11, 27, 20, 10, tzinfo=timezone.utc).timestamp()     # 3:10 PM EST
        self.assertEqual(R.et_text(t), "Nov 27 3 PM ET")
        self.assertEqual(R.et_text(datetime(2026, 11, 28, 4, 40, tzinfo=timezone.utc).timestamp()), "Nov 28 12 AM ET")
        # the hand rule (no tz database) agrees with zoneinfo around both 2026 switches
        for y, m, d, hh, want in ((2026, 3, 8, 6, -5), (2026, 3, 8, 7, -4), (2026, 11, 1, 5, -4), (2026, 11, 1, 6, -5),
                                  (2026, 7, 1, 12, -4), (2027, 1, 15, 12, -5)):
            self.assertEqual(R._et_offset_h(datetime(y, m, d, hh, tzinfo=timezone.utc).timestamp()), want, (y, m, d, hh))
        with mock.patch.dict("sys.modules", {"zoneinfo": None}):
            self.assertEqual(R.et_text(t), "Nov 27 3 PM ET")

    def test_alert_passed_over_stop_and_no_burn(self):
        self.history([row(-6, 8000, 0)])
        r = R.compute(total_of(row(0, 8100, 0)), self.hist, self.status, 9200.0, 8000.0)
        r["burn_alert"] = {"active": False}
        self.assertIn("$8,000 alert passed", R.line(r))
        r = R.compute(total_of(row(0, 9300, 0)), self.hist, self.status, 9200.0, 8000.0)
        self.assertTrue(R.line(r).startswith("none: over the $9,200 hard stop"))
        self.assertIsNone(r["hours_to_stop"])
        r = R.compute(total_of(row(0, 8000, 0)), self.hist, self.status, 9200.0, 8000.0)
        self.assertTrue(R.line(r).startswith("no burn over the last 6 h"))


class Alert(Tmp):
    def setUp(self):
        super().setUp()
        self.lin = self.tmp / "runs" / "lineage-3"
        self.lin.mkdir(parents=True)
        (self.lin / "events.jsonl").write_text('{"event": "shift-started"}\n')

    def at(self, h: float, burn: float) -> dict:
        """A runway block at hour h with a 6 h burn of `burn` $/h (fleet 90 %)."""
        return {"as_of": iso(T0 + h * 3600), "total": 2000.0, "stop_at": 9200.0, "alert_at": 8000.0,
                "burn_6h": {"usd_h": burn, "fleet_usd_h": round(burn * 0.9, 2), "llm_usd_h": round(burn * 0.1, 2),
                            "other_usd_h": 0.0, "by_campaign_usd_h": {"jh-l1": round(burn * 0.8, 2), "jh-ft4b": round(burn * 0.1, 2)}},
                "fleet_run_rate": {"usd_h": 30.0, "by_campaign": {"jh-l1": 25.0, "jh-ft4b": 5.0}},
                "hours_to_stop": 100.0, "days_to_stop": 4.17, "stop_eta": iso(T0 + 100 * 3600), "stop_eta_et": "x",
                "hours_to_alert": 50.0}

    def events(self) -> list[dict]:
        return [json.loads(x) for x in (self.lin / "events.jsonl").read_text().splitlines()][1:]

    def test_fires_once_per_crossing_and_rearms_after_two_hours_below_40(self):
        seq = [(0, 44.9, False), (0.25, 45.5, True), (0.5, 60, False), (0.75, 39, False), (1.0, 41, False),
               (1.25, 39.9, False), (2.0, 30, False), (3.0, 50, False), (3.25, 39, False), (5.0, 39.5, False),
               (5.25, 46, False), (5.5, 39, False), (7.0, 39, False), (7.5, 39, False), (7.75, 46, True)]
        fired = []
        for h, burn, want in seq:
            n = len(self.events())
            st = R.burn_alert(self.at(h, burn), self.out, self.lin)
            fired.append(len(self.events()) > n)
            self.assertEqual(fired[-1], want, (h, burn))
            if h == 3.0:   # 39.9 from 1.25 h, but 50 at 3.0 h: still fired, the re-arm clock restarts
                self.assertTrue(st["active"])
            if h == 5.25:  # below 40 from 3.25 h to 5.0 h (1.75 h), then 46: not re-armed, so no second firing
                self.assertTrue(st["active"])
                self.assertTrue((self.out / "ALERT-BURN45").exists())
        ev = self.events()
        self.assertEqual([e["event"] for e in ev], ["spend-burn-alert"] * 2)
        self.assertEqual(ev[0]["burn_usd_h"], 45.5)
        self.assertEqual(ev[0]["fleet_run_rate_by_campaign"], {"jh-l1": 25.0, "jh-ft4b": 5.0})
        self.assertIn("passed $45/h", ev[0]["summary"])
        body = json.loads((self.out / "ALERT-BURN45").read_text())
        self.assertEqual(body["burn_usd_h"], 46)
        self.assertEqual(body["contributors"]["burn_6h_by_campaign"], {"jh-l1": 36.8, "jh-ft4b": 4.6})
        self.assertEqual(body["contributors"]["llm_usd_h"], 4.6)
        kinds = [json.loads(x)["kind"] for x in (self.out / "burn-alerts.jsonl").read_text().splitlines()]
        self.assertEqual(kinds, ["fired", "re-armed", "fired"])

    def test_rearm_removes_the_alert_file_and_nothing_else_is_touched(self):
        R.burn_alert(self.at(0, 50), self.out, self.lin)
        self.assertTrue((self.out / "ALERT-BURN45").exists())
        R.burn_alert(self.at(1, 30), self.out, self.lin)
        st = R.burn_alert(self.at(3, 30), self.out, self.lin)
        self.assertFalse(st["active"] or (self.out / "ALERT-BURN45").exists())
        self.assertEqual(sorted(p.name for p in self.lin.iterdir()), ["events.jsonl"])
        self.assertEqual(sorted(p.name for p in self.out.iterdir()),
                         ["burn-alert.json", "burn-alerts.jsonl", "history.jsonl"] if self.hist.exists() else
                         ["burn-alert.json", "burn-alerts.jsonl"])

    def test_no_lineage_still_writes_the_file_and_no_window_changes_nothing(self):
        st = R.burn_alert(self.at(0, 80), self.out, None)
        self.assertTrue(st["active"] and (self.out / "ALERT-BURN45").exists())
        self.assertEqual(self.events(), [])
        r = self.at(9, 0)
        r["burn_6h"] = None
        self.assertTrue(R.burn_alert(r, self.out, None)["active"])


class SpendWrite(Tmp):
    def test_write_puts_the_runway_in_total_json_summary_and_history(self):
        runs = self.tmp / "runs"
        lin = runs / "lineage-3"
        lin.mkdir(parents=True)
        (lin / "ADOPTION-RULE.md").write_text("rule\n")
        (lin / "state.json").write_text("{}")
        rows = [row(-6 + i * 0.25, 1000 + i * 0.25 * 46, 100, camp={"jh-l1": 1000 + i * 0.25 * 46}) for i in range(24)]
        self.history(rows)
        cur = row(0, 1000 + 6 * 46, 100)
        t = {**total_of(cur, {"jh-l1": 1000 + 6 * 46}), "budget": 10000.0, "remaining": 1.0, "alert": False,
             "alert_threshold": 8000.0, "budget_stop": False, "stop_at": 9200.0, "stop_reserve": 800.0,
             "by_lineage": {}, "live": {"running": [], "stopped": []}, "core_vs_tracker": {}, "boxes": [],
             "warnings": [], "gaps": []}
        with mock.patch.multiple(S, OUT=self.out, RUNS=runs, FLEET=self.tmp, ALERT_AT=8000.0, STOP_AT=9200.0):
            (self.tmp / "status.json").write_text(self.status.read_text())
            S.write(t)
        tj = json.loads((self.out / "total.json").read_text())
        self.assertEqual(tj["runway"]["burn_6h"]["usd_h"], 46.0)
        self.assertTrue(tj["runway"]["burn_alert"]["active"])
        self.assertIn("; burn over $45/h (ALERT-BURN45)", tj["runway"]["line"])
        self.assertIn("**Runway:** ", (self.out / "SUMMARY.md").read_text())
        last = json.loads(self.hist.read_text().splitlines()[-1])
        self.assertEqual((last["by_campaign"], last["burn_6h_usd_h"], last["fleet_run_rate_usd_h"]),
                         ({"jh-l1": 1276.0}, 46.0, 20.44))
        self.assertEqual(json.loads((lin / "events.jsonl").read_text())["event"], "spend-burn-alert")

    def test_a_broken_runway_never_stops_the_total(self):
        t = {"as_of": iso(T0), "total": 1.0, "budget": 10000.0, "remaining": 1.0, "alert": False, "stop_at": 9200.0,
             "by_category": {}, "by_lineage": {}, "by_campaign": {}, "burn_usd_per_h": 0.0,
             "live": {"running": [], "stopped": []}, "core_vs_tracker": {}, "boxes": [], "warnings": [], "gaps": []}
        with mock.patch.multiple(S, OUT=self.out, RUNS=self.tmp / "runs", FLEET=self.tmp), \
                mock.patch.object(S, "_runway_module", side_effect=RuntimeError("boom")):
            S.write(t)
        tj = json.loads((self.out / "total.json").read_text())
        self.assertNotIn("runway", tj)
        self.assertEqual(tj["total"], 1.0)


class DriverLines(Tmp):
    def test_last_md_line_and_status_block(self):
        now = T0
        with mock.patch.object(L, "SPEND_DIR", self.out):
            self.assertIsNone(L.runway_line(now))                       # no total.json: nothing (additive)
            (self.out / "total.json").write_text(json.dumps({"as_of": iso(now - 300), "total": 1176.3}))
            self.assertIsNone(L.runway_line(now))                       # an older spend.py: no runway
            (self.out / "total.json").write_text(json.dumps({"as_of": iso(now - 300), "total": 1176.3,
                                                             "runway": {"line": "8.4 days at $42/h (6 h burn)"}}))
            self.assertEqual(L.runway_line(now), "- runway: 8.4 days at $42/h (6 h burn)")
            self.assertTrue(L.runway_line(now + 7200).endswith("(STALE: as of " + iso(now - 300) + ")"))
            d = L.Driver.__new__(L.Driver)
            d.w = mock.Mock(now=lambda: now)
            repo = self.tmp / "repo"
            st = repo / "lineages/lineage-3/STATUS.md"
            st.parent.mkdir(parents=True)
            st.write_text("# Lineage 3 — status\n\n<!-- lineages.py: first-time -->\nF\n<!-- /lineages.py: first-time -->\n")
            self.assertEqual(d.write_spend_status(repo, 3), ["lineages/lineage-3/STATUS.md"])
            d.write_spend_status(repo, 3)
            txt = st.read_text()
            self.assertEqual(txt.count("<!-- lineages.py: spend -->"), 1)
            self.assertIn("- runway: 8.4 days at $42/h (6 h burn)\n<!-- /lineages.py: spend -->", txt)
            self.assertTrue(txt.startswith("# Lineage 3 — status\n\n<!-- lineages.py: first-time -->\nF\n"))


if __name__ == "__main__":
    unittest.main()
