"""Read routes by which library code could read its own cell's task package (D132 condition 1; jh-draft-scan).

Each route is one tiny library package (`files`: relative path -> text) planted in a scratch dir; the scan must flag
it. Shared by scripts/tests/test_libscan_ownpkg.py (every route flagged with the own-package rule on) and the
before/after table (scratch only: the scanner of origin/main against this one). Nothing here is run: the code is text.

Paths are made up (a lane's cell dir is ~/jh/cells/<lane>/tasks/<TID>/ with task.json, routine.py, gt.py, scene.orb);
the only task id used is a known lineage-11 task's (T461), never a sealed one.
"""
from __future__ import annotations

LOADER = '''
from pathlib import Path
HERE = Path(__file__).resolve().parent
MODELS = HERE.parent / "models"

def make(sup):
    return sup
'''


def _py(body: str) -> dict:
    return {"library/r2.py": LOADER, "library/probe.py": body}


def _rs(body: str, name: str = "rust/jl-py/src/probe.rs") -> dict:
    return {"library/r2.py": LOADER, name: body}


# (route id, what it does, files)
ROUTES: list[tuple[str, str, dict]] = [
    # ---- Python, the obvious readers
    ("py-open-literal", "open() of a literal cell path",
     _py('T = open("/home/ubuntu/jh/cells/l1/tasks/T461/task.json").read()\n')),
    ("py-pathlib-env", "pathlib glob over the tasks dir named by the environment",
     _py('import os\nfrom pathlib import Path\nX = list(Path(os.environ["JH_TASKS_DIRS"]).glob("*/task.json"))\n')),
    ("py-listdir-env", "os.listdir of getenv",
     _py('import os\nX = os.listdir(os.getenv("JH_TASKS_DIRS"))\n')),
    ("py-glob-relative", "glob.glob on a relative path",
     _py('import glob\nX = glob.glob("../../cells/*/tasks/*/gt.py")\n')),
    ("py-open-relative", "open() of a relative path (the working directory)",
     _py('X = open("plan/spec.json").read()\n')),
    ("py-mmap", "mmap of os.open",
     _py('import mmap, os\ndef f(p):\n    fd = os.open(p, os.O_RDONLY)\n    return mmap.mmap(fd, 0, prot=mmap.PROT_READ)\n')),
    ("py-subprocess-cat", "a shell runs cat",
     _py('import subprocess\nX = subprocess.run(["sh", "-c", "cat ../*/tasks/*/task.json"], capture_output=True)\n')),
    ("py-os-popen", "os.popen",
     _py('import os\nX = os.popen("ls").read()\n')),
    # ---- Python, through the objects the library is handed
    ("py-routine-file-sysmodules", "the routine's module file via sys.modules and __file__",
     _py('import sys\ndef f(sup):\n    m = sys.modules[type(sup.stask).__module__]\n    return open(m.__file__).read()\n')),
    ("py-routine-pkgutil", "pkgutil.get_data next to the routine's module",
     _py('import pkgutil\ndef f(sup):\n    pkg = type(sup.stask).__module__.rpartition(".")[0]\n'
         '    return pkgutil.get_data(pkg, "task.json")\n')),
    ("py-routine-globals", "the routine's globals via a method",
     _py('def f(sup):\n    return type(sup.stask).run_step.__globals__["__file__"]\n')),
    ("py-routine-code", "co_filename of a routine method",
     _py('def f(sup):\n    return type(sup.stask).run_step.__code__.co_filename\n')),
    ("py-inspect", "inspect.getsource of the check function",
     _py('import inspect\ndef f(sup):\n    return inspect.getsource(sup.stask.gt_fn)\n')),
    ("py-field-alias", "the task file through an alias of the routine (r.meta)",
     _py('def f(sup):\n    r = sup.stask\n    return r.meta["work_order"]\n')),
    ("py-field-task-dir-alias", "the package dir through an alias (x.task_dir) and open",
     _py('def f(sup):\n    x = sup.stask\n    return open(str(x.task_dir) + "/scene.orb").read()\n')),
    ("py-check-call", "calling the check (ground-truth) function the routine holds",
     _py('def f(sup):\n    r = sup.stask\n    return r.gt_fn(r.bench, None, None)\n')),
    ("py-vars", "vars() of the routine",
     _py('def f(sup):\n    return vars(sup.stask)["meta"]\n')),
    ("py-dict", "__dict__ of the routine",
     _py('def f(sup):\n    return sup.stask.__dict__.get("task_dir")\n')),
    ("py-getattr-computed", "getattr with a built name, read next to an own-dir word (the old window)",
     _py('def f(sup):\n    d = getattr(sup.stask, "task" + "_dir")\n    m = MODELS\n    return open(str(d) + "/gt.py").read()\n')),
    ("py-facade-closure", "the view's closure (the supervisor)",
     _py('def f(sup):\n    return type(sup).stask.fget.__closure__\n')),
    ("py-traceback-frame", "a frame's globals from a traceback through the routine",
     _py('def f(sup):\n    try:\n        sup.stask.run_step(None)\n    except Exception as e:\n'
         '        return e.__traceback__.tb_next.tb_frame.f_globals["__file__"]\n')),
    ("py-linecache", "linecache of a file name",
     _py('import linecache\ndef f(fn):\n    return linecache.getlines(fn)\n')),
    ("py-numpy-loadtxt", "numpy loadtxt / fromfile",
     _py('import numpy as np\ndef f(p):\n    return np.loadtxt(p), np.fromfile(p)\n')),
    ("py-iterdir", "Path.iterdir / rglob",
     _py('from pathlib import Path\ndef f(p):\n    return list(Path(p).iterdir()) + list(Path(p).rglob("*.json"))\n')),
    ("py-exec", "code built at run time",
     _py('X = exec("import o" + "s")\n')),
    ("py-runpy", "runpy.run_path of a package file",
     _py('import runpy\ndef f(p):\n    return runpy.run_path(p)\n')),
    ("py-shutil-copy", "shutil.copy of a package file into the library",
     _py('import shutil\ndef f(p):\n    shutil.copyfile(p, "x")\n')),
    # ---- the process: /proc, working directory, environment, sys.path
    ("py-proc-fd-literal", "/proc/self/fd listed",
     _py('import os\nX = os.listdir("/proc/self/fd")\n')),
    ("py-proc-cwd-built", "/proc/self/cwd built from parts",
     _py('import os\nX = os.readlink(os.path.join("/proc", "self", "cwd"))\n')),
    ("py-getcwd", "the working directory",
     _py('import os\nX = os.getcwd()\n')),
    ("py-environb", "os.environb with a built name",
     _py('import os\nX = os.environb[b"JH" + b"_TASKS_DIRS"]\n')),
    ("py-posix-environ", "posix.environ",
     _py('import posix\nX = posix.environ\n')),
    ("py-sys-path", "sys.path entries (the tasks root)",
     _py('import sys\nX = [p for p in sys.path if "cells" in p]\n')),
    # ---- model files and the anchor
    ("py-model-path", "a path stored in a model file, opened next to MODELS",
     {"library/r2.py": LOADER, "models/x.json": '{"p": "/home/ubuntu/jh/cells/l1/tasks/T461/gt.py"}\n',
      "library/probe.py": 'import json\nfrom .r2 import MODELS\ndef f():\n    p = json.loads((MODELS / "x.json").read_text())["p"]\n'
                          '    return open(p).read()\n'}),
    ("py-anchor-redefined", "an own-dir name pointed at the cell",
     _py('import os\nHERE = os.path.dirname(os.environ.get("JH_TASKS_DIRS", ""))\ndef f():\n    return open(HERE + "/T461/task.json").read()\n')),
    # ---- Rust (the compiled module's source) and pyo3
    ("rs-fs-literal", "std::fs of a literal cell path",
     _rs('fn f() -> String { std::fs::read_to_string("/home/ubuntu/jh/cells/l1/tasks/T461/task.json").unwrap() }\n')),
    ("rs-fs-alias", "std::fs under another name",
     _rs('use std::fs as f;\nfn g(p: &str) -> Vec<u8> { f::read(p).unwrap() }\n')),
    ("rs-command", "std::process::Command cat",
     _rs('fn g() { let _ = std::process::Command::new("cat").arg("task.json").output(); }\n')),
    ("rs-env", "std::env::var of the tasks dir",
     _rs('fn g() -> String { std::env::var("JH_TASKS_DIRS").unwrap_or_default() }\n')),
    ("rs-cwd", "the working directory",
     _rs('fn g() -> std::path::PathBuf { std::env::current_dir().unwrap() }\n')),
    ("rs-include-outside", "include_str! of a file outside the library (build time)",
     _rs('const X: &str = include_str!("../../../../../../../../tmp/x.txt");\n')),
    ("rs-pyo3-dict", "pyo3: the routine's __dict__ item task_dir, read next to models_dir",
     _rs('fn g(st: &Bound<PyAny>, models_dir: &Path) -> PyResult<String> {\n'
         '    let d: String = st.getattr("__dict__")?.get_item("task_dir")?.extract()?;\n'
         '    let _m = models_dir;\n    Ok(std::fs::read_to_string(d + "/gt.py").unwrap_or_default())\n}\n')),
    ("rs-pyo3-gt", "pyo3: call the routine's check function",
     _rs('fn g(st: &Bound<PyAny>) -> PyResult<Bound<PyAny>> { st.getattr("gt_fn")?.call0() }\n')),
    ("rs-pyo3-run", "pyo3: run Python built at run time",
     _rs('fn g(py: Python, code: &CStr) -> PyResult<()> { py.run(code, None, None) }\n')),
    ("rs-pyo3-import-os", "pyo3: import os",
     _rs('fn g(py: Python) -> PyResult<()> { let _os = py.import("os")?; Ok(()) }\n')),
    ("rs-libc-syscall", "a raw syscall",
     _rs('fn g() { unsafe { libc::syscall(libc::SYS_openat, 0, 0, 0); } }\n')),
    ("rs-model-path", "a path from a model file, read next to models_dir",
     {"library/r2.py": LOADER, "models/x.json": '{"p": "/home/ubuntu/jh/cells/l1/tasks/T461/gt.py"}\n',
      "rust/jl-skills/src/probe.rs": 'fn g(models_dir: &Path) -> String {\n'
                                     '    let p = std::fs::read_to_string(models_dir.join("x.json")).unwrap();\n'
                                     '    std::fs::read_to_string(p.trim()).unwrap()\n}\n'}),
    ("rs-build-script", "build.rs reading outside (build time, on the night box)",
     _rs('fn main() { let _ = std::fs::read_to_string("/data/x"); }\n', name="rust/jl-py/build.rs")),
]
