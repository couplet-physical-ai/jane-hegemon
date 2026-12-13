"""The Rust library import check runs in ~/jh/libs even after the Isaac env.sh, which changes directory."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from stage import box as B


class ImportCheckCwd(unittest.TestCase):
    def test_cd_back_to_libs_after_env_sh(self):
        s = B.import_check_script("jhlib_x", "jane_lib")
        lines = s.splitlines()
        src = max(i for i, l in enumerate(lines) if "env.sh" in l)
        heredoc = min(i for i, l in enumerate(lines) if "<<'PYEOF'" in l)
        cds = [i for i, l in enumerate(lines) if l.startswith(f"cd {B.HOME}/libs")]
        self.assertTrue(any(src < i < heredoc for i in cds), s)

    def test_script_imports_from_libs_when_env_sh_moves_away(self):
        # a fake HOME/libs with a package, and a fake env.sh that cds elsewhere: the import must still find it
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            pkg = home / "jh" / "libs" / "jhlib_x" / "library"
            pkg.mkdir(parents=True)
            (home / "jh" / "libs" / "jhlib_x" / "__init__.py").write_text("")
            (pkg / "__init__.py").write_text("")
            (pkg / "jane_lib.py").write_text("")
            (pkg / "r1.py").write_text("")
            (home / "isaaclab3").mkdir()
            (home / "isaaclab3" / "env.sh").write_text(f"cd {d}\n")
            s = B.import_check_script("jhlib_x", "jane_lib").replace(B.HOME, str(home / "jh")).replace("~/", f"{home}/")
            s = s.replace("PY=python\n", "PY=python3\n")
            p = subprocess.run(["bash", "-c", s], capture_output=True, text=True, timeout=60)
            self.assertIn("IMPORT_OK", p.stdout, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
