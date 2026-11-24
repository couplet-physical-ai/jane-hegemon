"""T966: the kit's wipe teacher (tasks/kit/wiping.py: pick the scrub sponge by its handle, raster the taped area at a
5 N press held on the wrist reading, put it back in its tray), with this task's own challenge, kept in this file (no kit
change): the sponge is looked for in its tray first; when it is not there the routine stops with "the sponge is not in
its tray" (withheld in the mainline as kit:find_tool, restored by REPLAN_TO_OBSERVED, as the tool-use kit's own
find_tool); restored, it looks over the deck's left half (routine_cfg `search`), takes the sponge where it stands, wipes
and puts it back in its tray (`place`). Explicit key routine_cfg.wipe.find; nothing reads the world's variant.
No limits anywhere: nothing clamps a joint, a speed, a force or the workspace."""
from tasks.kit.wiping import make_wipe

FIND_RESTORE = ("REPLAN_TO_OBSERVED",)


def _make():
    Wipe = make_wipe()

    class Routine(Wipe):
        def withhold(self, report) -> list[str]:
            out = super().withhold(report)
            if self.wcfg().get("find") and "kit:find_tool" not in out:
                out.append("kit:find_tool")
            return out

        def _allowed(self, branch: str, reason: str) -> bool:
            if branch != "find_tool":
                return super()._allowed(branch, reason)
            if not self.mainline:
                return True
            if self.next_action in FIND_RESTORE or ((self.kit or {}).get("restore_branch")
                                                    and getattr(self, "cur_action", None) in FIND_RESTORE):
                return True
            self.withheld_fired.append({"id": "kit:find_tool", "reason": reason})
            if self.report_fn is not None:
                try:
                    self.report_fn("kit:find_tool", reason)
                except Exception:  # noqa: BLE001
                    pass
            return False

        def region(self, key: str, widen: float = 0.0) -> dict:
            if key == "pick" and getattr(self, "_search", False):
                r = super().region("search", widen)
                r["key"] = "pick"
                return r
            return super().region(key, widen)

        def run_step(self, action) -> dict:
            self._search = False
            if self.wcfg().get("find") and not getattr(self, "_aside", False):
                self.caption("look for the sponge in its tray")
                _cs, it = self.look("pick")
                if it is None:
                    why = "the sponge is not in its tray"
                    self.note("wiper_missing", where="tray")
                    if not self._allowed("find_tool", why):
                        return {"success": False, "reason": why, "attempts": 1}
                    self._search = True
                    self.caption("look over the deck for the sponge")
            return super().run_step(action)

    return Routine


def __getattr__(name):   # tasks.T966.routine:Routine (lazy: the lab tree only on the box)
    if name == "Routine":
        cls = _make()
        globals()[name] = cls
        return cls
    raise AttributeError(name)
