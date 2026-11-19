"""Lineage 4 gen 0 (Nov 19): two nights of one round staged the same fresh runtime at once; the shared `passwd.tmp` was
renamed by one under the other (FileNotFoundError, a night lost). write_identity must survive concurrent writers."""
from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path

from night.sandbox import Sandbox


class IdentityRace(unittest.TestCase):
    def test_concurrent_writers_never_fail(self):
        with tempfile.TemporaryDirectory() as d:
            rt = Path(d)
            errs: list[BaseException] = []
            for _ in range(20):
                for f in rt.iterdir():
                    f.unlink()
                boxes = [Sandbox(rt=rt, work=rt, home=rt, uid=1500, gid=1500) for _ in range(8)]
                go = threading.Barrier(len(boxes))

                def write(sb: Sandbox) -> None:
                    try:
                        go.wait()
                        sb.write_identity()
                    except BaseException as e:  # noqa: BLE001
                        errs.append(e)

                ts = [threading.Thread(target=write, args=(b,)) for b in boxes]
                for t in ts:
                    t.start()
                for t in ts:
                    t.join()
                self.assertEqual(errs, [])
                self.assertIn(":1500:1500:", (rt / "passwd").read_text())
                self.assertEqual(sorted(p.name for p in rt.iterdir()), ["group", "passwd"])   # no temp left behind


if __name__ == "__main__":
    unittest.main()
