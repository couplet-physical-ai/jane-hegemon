"""floor.view: the narrow view of the cell the library is given (D108 rule 3; exam key `library_view: "narrow"`).

    "hooks": ["floor.view:make_hook", <the floor hook>, ...]     (stage/viewspec.py puts it first, only under the key)
    "crystal": {..., "view": "narrow"}

The library is code the nights write. Without this hook it is handed, on every shift, the supervisor object
(`make(sup)` in learning.novel.crystal.load_library), the shift's task id as the first argument of every decision
(`lib.decide(self.task, ...)`, `lib.default_decide(self.task, ...)`) and the supervisor again in every recovery
callable it returns (`run(sup, ex)`, `pre(sup, ex)`, an accept's `run(sup, ex)`). With it, for this episode process:

- `make()` gets a **CellView**: `task` = the cell's kind token, `stask` (the routine, the robot's own geometry,
  planners and notes), `bench`, `wide` (read and set: the supervisor's wider-look state), `touch` (floor/touch.py),
  `look` (floor/vlm.py), `ccfg` (a copy of the crystal settings without `view`). Every other name raises
  AttributeError "<name>: not available". The view holds the supervisor in a closure, never as an attribute.
- The library object is wrapped (**LibView**): decide and default_decide get the kind token instead of the task id;
  the `run` / `pre` callables of an answer and an accept's `run` are called with the CellView. monitor, hold, accept
  and every other attribute pass through unchanged (floor.escalation's `fn == getattr(self.lib, kind)` still holds).
- Kind token: "P4a" for pick-and-place (the token the seed library already tests), "kit" for every kit task
  (tasks/kit/register.py KIT_KIND: the same token is the key of the cell's own work order in S.TASK_TEXT and of
  `retry_tasks` under the narrow registration), a lab procedure (P1 ... P7) keeps its name.

The hook is constructed before the floor supervisor (stage/viewspec.py puts it first), so the wrapper is in place when
the supervisor loads its library. after_policy -> hook_results["view"] = {"view": "narrow", "kind", "libraries": n
loaded through the view}: stage/conformance.py's narrow-view rows read it. Without `crystal.view == "narrow"` in the
spec the hook installs nothing and reports {"view": "wide"}.

What this does not close: Python can still reach the supervisor from objects it hands out (the routine's own fields,
a bound method's __self__, the garbage collector) and the cell's own files and environment. scripts/libscan.py flags
such reads (D108 rule 1); other tasks' packages are kept off the box per cell (D108 rule 7).
"""
from __future__ import annotations

import logging
import re

log = logging.getLogger("floor.view")

KIT = "kit"
NARROW = "narrow"
VIEW_ATTRS = ("task", "stask", "bench", "wide", "touch", "look", "ccfg")
_PROCEDURE = re.compile(r"P\d[a-z]?")
_STATE = {"installed": False, "libraries": 0}


def kind_of(task) -> str:
    """The cell's kind token: a lab procedure's own name (P4a is pick-and-place), "kit" for every other task."""
    t = str(task or "")
    return t if _PROCEDURE.fullmatch(t) else KIT


def narrow(spec_or_ccfg: dict | None) -> bool:
    """Is the narrow view asked for? Takes a spec (its crystal block) or a crystal settings dict."""
    d = spec_or_ccfg or {}
    c = d.get("crystal") if isinstance(d.get("crystal"), dict) else d
    return isinstance(c, dict) and c.get("view") == NARROW


def cell_view(sup):
    """The CellView of supervisor `sup` (see the module doc)."""
    kind = kind_of(getattr(sup, "task", None))

    def get(name):
        return getattr(sup, name)   # AttributeError when the supervisor has none: hasattr() stays False

    def ccfg(_self):
        c = getattr(sup, "ccfg", None)
        return {k: v for k, v in c.items() if k != "view"} if isinstance(c, dict) else c

    def set_wide(_self, v):
        sup.wide = v

    def no(_self, name):
        raise AttributeError(f"{name}: not available")

    def no_set(_self, name, _v):
        if name != "wide":
            raise AttributeError(f"{name}: not available")
        sup.wide = _v

    ns = {"__slots__": (), "__module__": __name__, "__getattr__": no, "__setattr__": no_set,
          "__repr__": lambda _self: "<cell>", "task": property(lambda _self: kind),
          "stask": property(lambda _self: get("stask")), "bench": property(lambda _self: get("bench")),
          "touch": property(lambda _self: get("touch")), "look": property(lambda _self: get("look")),
          "wide": property(lambda _self: get("wide"), set_wide), "ccfg": property(ccfg)}
    return type("CellView", (), ns)()


def _calls(r, view, keys):
    """An answer dict with its recovery callables bound to the view instead of the supervisor."""
    if not isinstance(r, dict) or not any(callable(r.get(k)) for k in keys):
        return r
    out = dict(r)
    for k in keys:
        fn = out.get(k)
        if callable(fn):
            out[k] = _bound(fn, view)
    return out


def _bound(fn, view):
    def call(_sup, *a, **kw):
        return fn(view, *a, **kw)

    call.__wrapped__ = fn   # the library's own callable (what it returned), for comparisons
    return call


class LibView:
    """The library as the supervisor calls it, with the kind token and the CellView in place of the id and itself."""

    def __init__(self, lib, view, kind: str):
        self.__dict__["_lib"], self.__dict__["_view"], self.__dict__["_kind"] = lib, view, kind

    def decide(self, _task, *a, **k):
        return _calls(self._lib.decide(self._kind, *a, **k), self._view, ("run", "pre"))

    def default_decide(self, _task, *a, **k):
        return _calls(self._lib.default_decide(self._kind, *a, **k), self._view, ("run", "pre"))

    def accept(self, *a, **k):
        return _calls(self._lib.accept(*a, **k), self._view, ("run",))

    def __getattr__(self, name):
        return getattr(self.__dict__["_lib"], name)

    def __setattr__(self, name, v):
        setattr(self._lib, name, v)


def install() -> None:
    """Wrap learning.novel.crystal.load_library once per process: a supervisor whose crystal settings say
    view = narrow loads its library through the view; any other loads exactly as before."""
    if _STATE["installed"]:
        return
    from learning.novel import crystal as C  # noqa: PLC0415 - the lab, on the box's path

    orig = C.load_library

    def load_library(name, sup):
        if not narrow(getattr(sup, "ccfg", None)):
            return orig(name, sup)
        view = cell_view(sup)
        lib = orig(name, view)
        _STATE["libraries"] += 1
        return LibView(lib, view, view.task)

    load_library._view = True
    C.load_library = load_library
    _STATE["installed"] = True


class ViewHook:
    name = "view"

    def __init__(self, spec: dict):
        self.on = narrow(spec)
        self.kind = kind_of(spec.get("task"))
        if self.on:
            install()

    def after_policy(self, ctx, ex, stask) -> dict:
        if not self.on:
            return {"view": "wide"}
        return {"view": NARROW, "kind": self.kind, "libraries": int(_STATE["libraries"])}


def make_hook(spec: dict):
    return ViewHook(spec)
