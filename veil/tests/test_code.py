"""The code Veil: comments and docstrings go, code still runs; references keep signatures; the library copy is clean."""
import json
import tempfile
import unittest
from pathlib import Path

from veil.code import api_reference, code_hits, self_attributes, strip_source
from veil.core import lint
from veil.logs import VeilWriter
from veil.reading import copy_library, veil_python
from veil.tests.fixtures import make_library

SRC = '''"""Module doc: verified in sim on seed 940000 (the referee scores it)."""
import random  # seeded per episode


class Routine:
    """The routine (Isaac renders the frames)."""

    def __init__(self, r: float = 0.0127):
        self.r = r          # radius
        self.mass = 0.027
        self.events: list = []

    def pick(self, side: str, ball) -> dict:
        """Pick the ball.

        Line two of the doc stays.
        This line mentions the chaos scenario.
        """
        return {"side": side, "ball": ball}


def only_doc():
    """Only a docstring: the body must stay valid."""


def uses_seed(seed=0):
    return random.Random(seed).random()
'''


class Strip(unittest.TestCase):
    def test_strip_keeps_code_runnable(self):
        out = strip_source(SRC)
        ns: dict = {}
        exec(compile(out, "x", "exec"), ns)
        self.assertEqual(ns["Routine"]().pick("left", 1), {"side": "left", "ball": 1})
        self.assertIsNone(ns["only_doc"]())
        self.assertNotIn("sim", out.lower().replace("uses_seed", ""))
        self.assertNotIn("#", out)
        self.assertNotIn("Isaac", out)
        # identifiers are code: reported as debt, never renamed
        words = {w.lower() for _, w, _ in code_hits(out)}
        self.assertEqual(words, {"seed"})

    def test_reference(self):
        md, st = api_reference(SRC, "lab_autonomy.demo", ["Routine.pick", "only_doc"], title="Demo",
                               attributes={"Routine": self_attributes(SRC, "Routine")})
        self.assertIn("def pick(self, side: str, ball) -> dict", md)
        self.assertIn("Line two of the doc stays.", md)
        self.assertNotIn("chaos", md)
        self.assertNotIn("Isaac", md)
        self.assertEqual(st["doc_lines_dropped"], 2)
        self.assertIn("`r`, `mass`, `events`", md)
        self.assertEqual(lint(md), [])

    def test_utf8_columns(self):
        src = 'x = "héllo"  # a sim comment\ny = 2\n'
        self.assertEqual(strip_source(src), 'x = "héllo"\ny = 2\n')


class LibraryCopy(unittest.TestCase):
    def test_copy_is_clean_and_runs(self):
        tmp = Path(tempfile.mkdtemp())
        pkg = make_library(tmp / "pkg")
        w = VeilWriter(tmp / "ws")
        info = copy_library(pkg, w, "lib")
        self.assertEqual(info["py"], ["__init__.py", "r1.py", "test_r1.py"])
        for p in (tmp / "ws").rglob("*"):
            if p.is_file():
                self.assertEqual(lint(p.read_text()), [], p)
        m = json.loads((tmp / "ws" / "lib" / "models" / "hand.json").read_text())
        self.assertEqual(m, {"rows": 10, "shifts": 4, "band": [0.05, 0.5], "coef": [0.1, 0.2]})
        r1 = (tmp / "ws" / "lib" / "library" / "r1.py").read_text()
        ns: dict = {"__file__": str(tmp / "ws" / "lib" / "library" / "r1.py")}
        exec(compile(r1, "r1", "exec"), ns)
        self.assertEqual(ns["make"](None).default_decide("P4a", {}, {})["action"], "RETRY_STAGE")

    def test_rewrites(self):
        src = ('from learning.novel.library import r1 as R\nSPEC = "learning.novel.library.r1"\n'
               'att = lambda r: {"reason": r, "withheld_fired": []}\n'
               'CASES = [("withheld:T1.put_back_bad_spot: no straight-line path", "place")]\n')
        out = veil_python(src, is_test=True)
        self.assertIn("from library import r1 as R", out)
        self.assertIn('"library.r1"', out)
        self.assertIn('"T1.put_back_bad_spot: no straight-line path"', out)
        self.assertEqual(lint(out), [])


if __name__ == "__main__":
    unittest.main()
