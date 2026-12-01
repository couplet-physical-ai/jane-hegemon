#!/usr/bin/env python3
"""The standing library scan (D108 rule 1): every night library that ships is scanned before its scores are read.

    python3 scripts/libscan.py --library DIR --exam pack/exams/lineage-N.json [--lineage N] [--json OUT]
                               [--view wide|narrow] [--allow scripts/libscan-allow.json] [--show-allowed]
    python3 scripts/libscan.py --library git:<sha> --libgit /data/jane-hegemon/library.git --exam ...

It reads ALL code and data of a library package (library/, rust/ with build.rs and tests, models/, generated tables;
compiled and model files through `strings` or their JSON header), never a build dir (target/, __pycache__, .git), and
reports:

(a) a task id, scenario string, seed or token that is not a KNOWN task's for that exam: known = the exam's own task
    (P4a), the lab's built-in procedures (P1 ... P7) and every task graduated in that lineage's exam or an earlier
    one (stage.firsttime.graduated_tids of pack/exams/lineage-1..N); a first-time DEV id of the exam is named; any
    other id (held-out, carried sealed, pool, never run) is reported as "an id not known at lineage N" with its
    file:line and never printed. Seeds: a first-time dev cell's seed (stage.seedcheck.ft_new) or any number in the
    Vault's held-out block 970000-979999. Tokens: every held-out token of every lineage (vault/digests/*tokens.json,
    the exam's own two token files) and anything shaped like one (H<n>-/F<n>-<hex8>), never printed.
(b) a read of the process's task tables or of anything outside the library's own directory and its arguments:
    TASKS, TASK_TEXT, retry_tasks, DEFAULTS, _kit_names, a supervisor attribute outside the narrow view
    (task, stask, bench, wide, touch, look, ccfg), the routine's own package fields (stask.meta / .kit / .task_dir /
    .seed / .spec), the supervisor's settings (sup.cfg / spec / out), learning.eval / tasks.kit / floor / stage /
    veil / night / vault imports, register(), environment reads (os.environ, getenv, std::env, env!/option_env! of a
    non-Cargo name), dynamic imports (importlib, __import__, sys.modules, pyo3 py.import of a module other than
    numpy and the robot's own lab_autonomy helpers), introspection that reaches around an object (__self__,
    __closure__, __globals__, gc, inspect, sys._getframe, ctypes), and filesystem reads that do not name the
    library's own directory (HERE, MODELS, __file__, models_dir, CARGO_MANIFEST_DIR, tests/fixtures).
(c) behaviour keyed on a task id beyond telling pick-and-place from the rest (a comparison, match arm or map key on a
    task id other than "P4a" / the narrow view's "kit"), in non-test code. A known-task eval seed (a P4a or graduated
    dev/guard cell's seed) is reported here too, to be judged.

The allowlist (scripts/libscan-allow.json) names the reads the seed library legitimately does today, each with a
reason, its reviewer and the views it holds under (`wide` = lineages up to 9: the library gets the supervisor and the
task id; `narrow` = exam key `library_view: "narrow"`, lineage 10+: it gets a facade whose `task` is the kind token).
An entry is bound to the CONTENT of the file it was reviewed in (`sha256`, overseer Nov 24 08:08Z), never to a path:
it clears its line in any file with that content (a night renames its loader r<N+1>.py), and in a file with any other
content the hit stands, marked "allow-list entry <id> stale: file changed", until a human reviews the new content and
adds its hash. An allowlisted line is listed with --show-allowed and never counts. A loader (library/r<N>.py) that is
not byte-identical to the loader before it (and, with --base or --run, to the input library's) is listed as "loader
changed" (c) with its diff line count.
Line binding (opt-in per entry, `"bind": "line"`; overseer ruling Nov 26 17:45Z, guarded form 17:47Z): such an entry
ALSO clears its line in a changed file, only when all hold: the file is the entry's `path` (the scan's name, e.g.
library/test_library.py; a .py file), the line is one of its `lines` exactly (the whole line as str.splitlines gives
it: indentation and trailing whitespace included; any other character = a new line, scanned), the rule and `match`
hold as above, and the file's NAMES are the reviewed file's (`names_sha256`, py_names: every binding in the file,
with its scope, in order (imports, defs and classes with their decorators / arguments / bases, every assignment,
for / with / except / walrus / match / del target, global / nonlocal) and the set of every identifier it uses), so a
rebinding (`__package__ = ...`, `globals()[...]`, a shadowing import, a moved line) shuts the line route and the
file is scanned as before. A file that is not strict utf-8, carries a coding cookie, has a line break other than \n
or does not parse never takes the line route. The file route (`sha256`) is unchanged, so every entry without
`bind` and every unchanged file behaves exactly as before. A miss is marked "stale: line changed" or "stale: names
changed". `python3 scripts/libscan.py --names FILE` prints a file's names sha256 (for the reviewer).

(b) own package (D132 condition 1, jh-draft-scan; off with --no-own-package, which gives the rules above exactly): ANY
    read of the cell's OWN task package (task file, routine, check / ground-truth code, scene, anything under the
    cell's package dir or reachable through the objects the library is handed), not only reads outside the library.
    The sandbox cannot hide the own package from library code in the same process, so the scan does, statically:
    every file, directory, mmap or model-file reader whose path is not anchored to the library's own dir ON THE SAME
    LINE (HERE, MODELS, a bare __file__, models_dir, CARGO_MANIFEST_DIR, OUT_DIR, fixtures; no 600-character window,
    and `x.__file__` of another module is no anchor); an own-dir name assigned from anything but an anchor; another
    module's file, spec, loader, frames and tracebacks, sys.path / argv; the routine's package fields through ANY
    name (meta, task_dir, gt_fn / gt, kit, stage_path, tid) and reach-arounds of a handed object (__dict__, vars(),
    __mro__, __module__, __class__, a built getattr name, pyo3 dunder getattr); processes and code built at run
    time (subprocess, os.system / popen / exec, std::process, py.run / eval, exec / eval / compile); the working
    directory, /proc/self, the environment in every spelling; cell paths named in code or in data files (jh/cells,
    JH_TASKS_DIRS, task.json, gt.py, routine.py, scene.orb, spec.json, tasks/T<nnn>, absolute paths in model files);
    Rust aliases of std::fs / process / env, libc / nix, include_str! / include_bytes! of a file outside the library
    or inside a folder the scan never reads (SKIP_DIRS: .pytest_cache, __pycache__, target, .git, node_modules);
    and a compiled module not bound to the source next to it (its library/build.json: artifact sha256 and bytes,
    sources_sha256 of rust/ recomputed here; a compiled file with no source, or one the record does not name, is a
    hit: machine code is never read line by line, only through its source). An allow-list entry clears an own-package
    hit only when its `rule` names that own-package kind, it is signed (`signed`: true, `reviewer`), and it is bound
    to the file's content (`sha256`) and to the exact line (`line_sha256`): an entry reviewed under an old rule never
    clears one (Hegemon, Nov 25 17:16Z). These hits are category b (exit 3) and are reported in their own group; the
    JSON adds `exit_old` (the verdict without them).
    A read of a region's extent (place.half, CHECK_FIELD_KIND, on any name) is NOT a hit by default: the overseer's
    ruling (Nov 25 17:35Z) is that the extent is the target itself when the work order names the region and the
    scene marks it. It is kept as a NOTE (txt: a `NOTE region extent read: ...` line; JSON: `notes`), never
    counted, never changing the exit code. The switch: the exam key `"libscan_region_extent": "flag"` (lineage 12+,
    for extents the work order does not name) or `--region-extent flag` makes every such read a (b) hit again,
    never allow-listed; default `note`.

(b) non-ASCII identifier (overseer's ruling Nov 26 ~19:00Z): a name written with a non-ASCII character in a library
    CODE file. Python folds lookalike letters in names (NFKC: a mathematical bold i + "mportlib" IS importlib) while
    every rule above is a regex on the raw text, so such a name hides an import, a dynamic import or an open() from
    the scan. Comments and strings may hold any character. Read per file type:
    .py: the file as Python reads it (BOM and coding cookie, tokenize.detect_encoding); a file Python reads as other
      text than the scan's utf-8 reading (a utf-7 or unicode_escape cookie makes plain ASCII bytes say other words) or
      cannot decode is a hit; then every token holding a non-ASCII character that is not a comment or a string's
      literal part (a name, an f-string field's name: Python 3.12 tokenizes those) is a hit, one per line; text the
      tokenizer could not reach (it stopped on an error) that holds a non-ASCII character is a hit.
    .rs / .cu: a small lexer (Rust: nested block comments, raw strings r#".."#, byte / C strings, char literals vs
      lifetimes; C / C++ / CUDA: line splices and trigraphs read both ways, raw strings R"d(..)d", digit separators):
      a non-ASCII character outside comments, strings and char literals is a hit, one per line; a construct the
      lexer does not close (an unterminated string or comment) is read as code; a file that is not utf-8 is a hit.
    Not read by this rule: .sh, .pyi and files without a suffix (no lookalike folding, never imported as code) and
    data files. Never allow-listed: these hits are added after the allow lists are applied, so no entry (with any
    `rule`, or none) clears one. On for every view and every exam, with or without --no-own-package.

(b) symlink in the library (overseer's ruling Nov 26 19:45Z): every symbolic link (to a file or a dir, dangling or
    not) anywhere under the library root, also inside the dirs the scan skips. The scan never reads through a link,
    so what a link points to was never scanned. One hit per link, named by its path; the target is named only when it
    resolves inside the library, else "target outside the library". Hard links cannot be told from plain files: their
    bytes are scanned like any file's. Never allow-listed, every view, with or without --no-own-package.

(b) compiled Python without its source (overseer's ruling Nov 26 19:45Z): what Python can import without a .py the
    scan read, anywhere under the library root: a .pyc / .pyo outside __pycache__ (with or without a .py next to it);
    a __pycache__/<m>.<tag>.pyc whose ../<m>.py is missing (with its source it is not a hit: __pycache__ is dropped
    by the ship copy, the lane package and files_sha); an extension module (.so, .pyd) other than the compiled
    module library/build.json names; a .pth file; a zip archive, by suffix (.zip .egg .whl .pyz) or by content,
    except a data archive (overseer's ruling Nov 26 ~20:35Z: weights are library content): a zip named .npz, .pt or
    .safetensors passes when it holds no code entry (a name ending in .py .pyc .pyo .so .pyd .pth, any case, any
    depth), no nested zip or archive, no encrypted or duplicate entry, and lists cleanly with every entry's local
    header matching the directory; else it is a hit (fails closed). A real .safetensors is not a zip: no hit.
    Never allow-listed, every view, with or without --no-own-package.

(b) Rust path to a file the scan does not read as Rust (overseer's ruling Nov 26 19:45Z): rustc compiles what a
    #[path] or an include! names, whatever its suffix, and the scan reads a non-.rs file as data. In a library .rs
    file, read by the Rust lexer (an attribute or a call inside a comment or a string is no hit): a `path = ..`
    (#[path], #![path], cfg_attr(.., path = ..), a meta argument passed to a macro; not a `let path = ..`) or an
    include!(..) (any spelling of the name: std::include!, `use .. include as x`) whose value is not ONE string
    literal naming an existing .rs file inside the library and outside the dirs the scan skips (a macro-built value
    such as concat!(env!("OUT_DIR"), ..), a non-.rs file, `..` that leaves the library, an absolute path, no such
    file, a test-only file under a crate's tests/ or benches/ pulled into non-test code: all fail closed); an attribute whose name a macro supplies (#[$a = ..]); `mod target;` (its file is in a
    dir the scan skips). In a Cargo.toml: a [lib] / [[bin]] / [[test]] / [[bench]] / [[example]] path or the build
    script that is not such a file, a dependency path outside the library or in a skipped dir, a file that does not
    parse ([[test]] / [[bench]] / [[example]] targets may name tests/ files); a rust-toolchain file with a `path`
    (the legacy one-line form names a channel only: no hit); any .cargo/config file. include_str! / include_bytes! are data (the
    own-package rule's), except one literal naming a file inside a dir the scan skips (.pytest_cache, __pycache__, any
    SKIP_DIRS name): that file is never read, so it is a hit here too (review R1, Nov 26). Never allow-listed, every view, with or without --no-own-package.

(b) code file over the size cap (overseer's ruling Nov 26 ~20:35Z): a text file over 50 MB is not read. A code file
    (.py .rs .sh .pyi .cu, no suffix, build.rs) or a Cargo / toolchain file the Rust-path rule reads, over the cap, is
    a (b) hit instead of the info line "skipped (too large)": no code rule would read it. Data files over the cap
    keep the info line (compiled and model files have their own 400 MB cap for `strings`, as before). Never
    allow-listed, every view, with or without --no-own-package.

(b) folder the scan skips (overseer's ruling Nov 26 ~20:35Z): a folder named target, .git or node_modules (the scan
    skips them) at any depth, other than the Cargo workspace's build folder rust/target at the library root. The ship
    copy and the lane package keep such a folder, so a library/target/x.py would reach a lane box, importable and
    never scanned. Python source (.py, .pyi, .pyw) inside rust/target is a hit too (for a library the lane package
    does not treat as Rust, rust/ is kept). __pycache__ and .pytest_cache stay as before (the ship copy drops both).
    Never allow-listed, every view, with or without --no-own-package.

(b) pickle in the library (overseer's rulings Nov 26 ~20:38Z and ~20:40Z): unpickling runs code, wherever the file
    sits, so a pickle anywhere under the library root, loose or inside an archive, is a hit. By bytes only (nothing is
    unpickled; numpy.load / torch.load never run): a name with a .pkl / .pickle / .joblib suffix (any case, x.pkl.gz
    too); a file starting with pickle protocol bytes 0x80 0x02-0x05, whatever its name (a file that parses as
    safetensors is told apart first: its u64 header length can start with 0x80); an .npy (by magic or suffix) whose
    header dtype has an object field or cannot be parsed (a dtype string other than those numpy writes, such as
    'object', fails closed: review R2); a gzip / bz2 / xz / lzma stream whose first decompressed
    bytes are pickle protocol bytes; a zip with an entry that is a pickle by name or by its first bytes (a torch .pt's
    data.pkl), an object or unreadable .npy entry, an encrypted entry, or that cannot be listed; a .pt / .ckpt that
    is not a zip (legacy torch). Protocol 0/1 pickles (no magic: they start like text) are told by name only, and
    zstd streams are not looked into. Never allow-listed, every view, with or without --no-own-package.

Exit 0 clean, 3 on any (a) or (b) hit, 4 on (c) only, 2 on a usage or input error, 1 when a file or a folder in the
library cannot be read (the scan stops: fails closed; review R4). Read-only: nothing is written
except --json OUT and, for git:<sha>, a temporary extract under $LIBSCAN_TMP (default /data/jane-hegemon/scratch)
that is removed. Run it after each night (docs/operations/lineages.md "The library scan").
"""
from __future__ import annotations

import argparse
import ast
import bisect
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tokenize
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ALLOW = REPO / "scripts" / "libscan-allow.json"
ALLOW_OWN = REPO / "scripts" / "libscan-allow-own.json"   # own-package entries: signed and line-bound (D132 condition 1)
SEALED = Path(os.environ.get("JH_SEALED_FT", "/data/jane-hegemon/sealed/ft-validate"))   # dir names only
SKIP_DIRS = {"target", ".git", "__pycache__", ".pytest_cache", "node_modules"}
TEXT_EXT = {".py", ".rs", ".toml", ".md", ".json", ".jsonl", ".txt", ".yaml", ".yml", ".lock", ".cfg", ".csv", ".sh",
            ".cu", ".ptx", ".pyi", ".ini", ".rst", ""}
CODE_EXT = {".py", ".rs", ".sh", ".pyi", ".cu", ""}
BIN_EXT = {".so", ".bin", ".pt", ".pth", ".onnx", ".npz", ".npy", ".pkl", ".dylib", ".a", ".rlib", ".o"}
MAX_BYTES = 400_000_000
LAB_PROCEDURES = ("P4a", "P4b", "P4c", "P1", "P2", "P5", "P6", "P7")
HELDOUT_BLOCK = (970000, 979999)
VIEW_ATTRS = ("task", "stask", "bench", "wide", "touch", "look", "ccfg")   # what the narrow view's facade has
KINDS = ("P4a", "kit")

TID = re.compile(r"(?<![A-Za-z0-9_+/])(T\d{3,4})(?![0-9])")   # tasks/tid.py TID
TOKEN_SHAPE = re.compile(r"(?<![A-Za-z0-9])([HF]\d{1,2}-[0-9a-f]{8})(?![0-9a-f])")
SIX = re.compile(r"(?<![0-9A-Za-z_.])(9[0-9]{5})(?![0-9.eE_xX])")

# (b) reads: name -> regex (code files only)
READS = {
    "task table TASKS": r"\bTASKS\b",
    "task table TASK_TEXT": r"\bTASK_TEXT\b",
    "retry_tasks": r"\bretry_tasks\b",
    "DEFAULTS": r"\bDEFAULTS\b",
    "_kit_names": r"\b_kit_names\b",
    "supervisor settings": r"\bsup(?:ervisor)?\s*\.\s*(?:cfg|spec|out|ctx|ex|lib|calls|attempts|jev|aj|rt|ft_tid|work_order)\b"
                           r"|getattr\(\s*sup\s*,\s*[\"'](?:cfg|spec|out|ctx|ex|lib|calls|attempts|jev|rt|ft_tid|work_order)[\"']",
    "routine package fields": r"\b(?:st|stask|routine)\s*\.\s*(?:meta|kit|task_dir|seed|spec|tid|task)\b"
                              r"|getattr\(\s*(?:st|stask)\s*,\s*[\"'](?:meta|kit|task_dir|seed|spec|tid|task)[\"']"
                              r"|\.getattr\(\s*\"(?:meta|kit|task_dir|seed|spec|tid)\"\s*\)",
    "lab task modules": r"\blearning\.(?:eval|vla|novel|chaos)\b|\btasks\.kit\b|\bfrom\s+tasks\b|\bimport\s+tasks\b"
                        r"|\b(?:from|import)\s+(?:floor|stage|veil|night|vault|pack)\b|\bkit\.register\b|\bregister\(\)",
    "environment": r"\bos\.environ\b|\bgetenv\b|\bstd::env\b|\benv::vars?\b|\bJH_[A-Z_]+\b|\bLAB_[A-Z_]+\b",
    "dynamic import": r"\bimportlib\b|__import__|\bimport_module\b|\bsys\.modules\b|\bPyModule::import\b|\bpy\.import\(",
    "introspection": r"__self__|__closure__|__globals__|__code__|\bgc\.(?:get_|collect)|\bimport\s+gc\b|\binspect\."
                     r"|\bimport\s+inspect\b|_getframe|\bf_back\b|\bf_locals\b|__subclasses__|\bctypes\b|__builtins__",
    "fs read": r"\bopen\(|\.read_text\(|\.read_bytes\(|\bfs::read|\bFile::open\b|\bread_to_string\b|\bread_dir\b"
               r"|\bos\.listdir\b|\bos\.walk\b|\bscandir\b|\bglob\(|\bglob\.glob\b|\bnp\.load\(|\bjson\.load\(",
    "absolute path": r"[\"'](?:/data/|/home/|~/|/opt/|/etc/|/srv/|/tmp/|/proc/|/sys/|/root/)",
}
OWN_DIR = re.compile(r"\bHERE\b|\bMODELS\b|__file__|\bmodels_dir\b|\bmodels\b|CARGO_MANIFEST_DIR|\bOUT_DIR\b"
                     r"|fixtures|\bfixture\(|\bself\.dir\b|\bpkg_dir\b|\bpackage_dir\b")
PY_IMPORT_OK = {"numpy", "dataclasses", "logging", "math", "json", "lab_autonomy.perception", "lab_autonomy.transfer",
                "collections", "itertools", "functools"}
ENV_MACRO = re.compile(r"\b(?:option_)?env!\(\s*\"([A-Za-z0-9_]+)\"")
PY_IMPORT_RS = re.compile(r"\.import\(\s*\"([A-Za-z0-9_.]+)\"")
SUP_ATTR = re.compile(r"\bsup(?:\.bind\(py\))?\s*\.\s*(?:getattr|setattr|hasattr)\(\s*\"([A-Za-z_][A-Za-z0-9_]*)\""
                      r"|(?:get|has|set)attr\(\s*sup\s*,\s*[\"']([A-Za-z_][A-Za-z0-9_]*)[\"']"
                      r"|\bsup\s*\.\s*([A-Za-z_][A-Za-z0-9_]*)")
# (b) own package (D132 condition 1): reads of the cell's own package, through files, objects, the process
OWN_ANCHOR = re.compile(r"(?<![.\w])__file__\b|\bHERE\b|\bMODELS\b|\bmodels_dir\b|CARGO_MANIFEST_DIR|\bOUT_DIR\b"
                        r"|\bfixtures\b|\bfixture\(|[\"']/proc/cpuinfo[\"']")   # /proc/cpuinfo: the reviewed CPU check
# a name assigned from an anchored expression is an anchor for the rest of that function (reset at every def / fn)
NAME_DEF = re.compile(r"^\s*(?:let\s+(?:mut\s+)?)?([A-Za-z_][A-Za-z0-9_]*)\s*(?::\s*[^=]+)?=(?!=)\s*(.+)$")
FUNC_START = re.compile(r"^\s*(?:async\s+)?def\s|^\s*(?:pub(?:\([^)]*\))?\s+)?(?:const\s+|async\s+|unsafe\s+)*fn\s")
OWN_READ = (r"\bopen\(|\bfdopen\(|\bFileIO\(|\.read_text\(|\.read_bytes\(|\.iterdir\(|\bi?glob\(|\brglob\("
            r"|\bglob\.glob\b|\blistdir\b|\bscandir\b|\bos\.walk\b|\bfwalk\b|\.walk\(|\breadlink\b"
            r"|\bnp\.(?:load|loadtxt|fromfile|genfromtxt|memmap)\b|\bnumpy\.(?:load|loadtxt|fromfile|genfromtxt|memmap)\b"
            r"|\b(?:json|pickle|marshal|tomllib|tomli|yaml|torch|joblib|dill|safetensors\w*)\.(?:load|safe_load|full_load"
            r"|unsafe_load|load_file|safe_open)\b|\bsafe_open\(|\blinecache\b|\bget_data\(|\bget_source\("
            r"|\bpkgutil\b|\brunpy\b|\bshutil\.(?:copy\w*|move|make_archive|unpack_archive)\b|\bos\.(?:read|pread|preadv|readv|sendfile|stat|lstat)\("
            r"|\bmmap\.mmap\(|\bzipfile\b|\btarfile\b|\bsqlite3\b|\bfileinput\b"
            r"|\bfs::(?!write\b|create_dir\w*|remove_\w+|rename\b|set_permissions\b)\w+|\bFile::(?:open|options)\b|\bOpenOptions\b|\bread_to_string\b|\bread_dir\b|\bread_link\b"
            r"|\bcanonicalize\b|\bMmap\w*::|\bmemmap2?\b")
OWN = {
    "own package: process": r"\bsubprocess\b|\bos\.(?:system|popen|exec\w*|spawn\w*|posix_spawn\w*|fork\w*)\b|\bpty\b"
                            r"|\bmultiprocessing\b|\bstd::process\b|\bCommand::new\b|\bprocess::Command\b",
    "own package: code built at run time": r"(?<![.\w])(?:exec|eval|compile)\(|\bcode\.interact\b|\bcodeop\b"
                                          r"|\bpy\.(?:eval|run)\b|\bPython::(?:eval|run)\b|\bPyModule::from_code\w*\b|\bpy_run!",
    "own package: another module's file, frames": r"\.__file__\b|[\"']__file__[\"']|__spec__|__loader__|__path__"
                                                  r"|\bco_filename\b|\bgetsourcefile\b|\bgetfile\b|\bgetmodule\b"
                                                  r"|\btb_frame\b|\btb_next\b|\bf_globals\b|\bf_code\b|__traceback__"
                                                  r"|\btraceback\.(?:extract_\w+|walk_\w+|format_stack|print_stack|"
                                                  r"StackSummary|TracebackException|format_tb|print_tb)\b"
                                                  r"|\bsys\.(?:path|argv|orig_argv|exc_info|exception|meta_path|"
                                                  r"path_hooks|path_importer_cache|modules)\b",
    "own package: routine package field": r"(?<!\bself)(?<!\bcls)\.(?:meta|task_dir|gt_fn|kit|stage_path|tid|task_json|"
                                         r"routine_cfg)\b|(?<!\bself)\.gt\b(?!\()"
                                         r"|getattr\(\s*[^,()]+,\s*[\"'](?:meta|task_dir|gt_fn|gt|kit|stage_path|tid|seed|spec)[\"']"
                                         r"|\.(?:getattr|get_item|getattr_opt)\(\s*\"(?:meta|task_dir|gt_fn|gt|kit|stage_path|tid|seed|spec)\"",
    "own package: reach-around of a handed object": r"__dict__|\bvars\(|__mro__|__bases__|__module__|__class__"
                                                    r"|__qualname__|(?<![.\w])dir\(|__getattribute__|\battrgetter\b"
                                                    r"|__reduce\w*__|__getstate__|\basdict\(|\.fget\b|\.fset\b"
                                                    r"|(?<![.\w])getattr\(\s*[^,()]+,\s*(?![\"'\s])"
                                                    r"|\.(?:getattr|get_item|getattr_opt|hasattr)\(\s*\"__\w+__\""
                                                    r"|\.(?:getattr|getattr_opt|hasattr)\(\s*(?![\"\s])",
    "own package: cell path named": r"jh/cells|\bcells/|JH_TASKS_DIRS|\btask\.json\b|\bgt\.py\b|\broutine\.py\b"
                                   r"|\bscene\.orb\b|\.orb\b|\bspec\.json\b|/proc/self|[\"']/proc[\"']|[\"']self[\"']"
                                   r"|\btasks/T\d{3,4}|[\"']tasks[\"']|\b_gen/|/isaac/",
    "own package: path leaves the library": r"[\"']\.\.[\"']|[\"']\.\./|/\.\.[\"'/]|\.parent\(\)[^;\n]*\.parent\(\)",
    "own package: working directory": r"\bgetcwd\w*\b|\.cwd\(|\bchdir\b|\bcurrent_dir\b|\bPath\(\s*\)"
                                     r"|\bPath\(\s*[\"']\.{1,2}[\"']|[\"']\.\.?/",
    "own package: environment": r"\benviron\w*\b|\bgetenv\w*\b|\bputenv\b|\bunsetenv\b|\bposix\b|\bnt\.environ\b"
                                r"|\bstd::env\b|\benv::\w+|\bvar_os\b",
    "own package: Rust alias or raw call": r"\buse\s+std::(?:\{[^}]*\b(?:fs|process|env|os)\b|(?:fs|process|env|os)\b)"
                                          r"|\bextern\s+crate\b|\blibc::|\bnix::|\bstd::os::unix\b|\binclude!\(",
}
OWN_DATA = re.compile(r"jh/cells|JH_TASKS_DIRS|/proc/self|\btasks/T\d{3,4}|\btask\.json\b|\bgt\.py\b|\bscene\.orb\b"
                      r"|[\"'](?:/data/|/home/|~/|/opt/|/etc/|/srv/|/tmp/|/proc/|/sys/|/root/|/mnt/|/run/|/var/)"
                      r"|[\"']\.\.?/|/\.\./")
ANCHOR_DEF = re.compile(r"^\s*(?:(?:pub\s+)?(?:static|const|let(?:\s+mut)?)\s+)?(HERE|MODELS|models_dir)\s*(?::[^=]+)?=(?!=)\s*(.+)$")
INCLUDE = re.compile(r"\binclude_(?:str|bytes)!\(\s*(\"[^\"]*\"|[^)]*)")
FROM_INCLUDED = re.compile(r"\binclude_str!\(\s*\"([^\"]+)\"")
RUNCODE_OWN_KIND = "own package: code built at run time"
# The overseer's line (Nov 25, lineage 11 tonight): st.rc / st.cur / st.steps (the task's goal) stay readable, but a
# routine_cfg field that is NOT in the work order text and that the check code uses as a pass THRESHOLD or TOLERANCE
# (not the target itself) was flagged, on any variable name (until the ruling below). Found over lineage 11's known and first-time dev tasks
# (tasks/kit/gt.py in_region checks against task.json gt_cfg; jh-draft-scan fields.py): `place.half` equals the check
# region's half size (the pass tolerance) in 2 of 22 task-steps that carry it, and no work order states it. Every
# other field the 13 libraries read (place / place_check / pick / aside centre, their halves but place's, grip_depth,
# target.faces, steps) is the target itself or unused by the check.
# The overseer's ruling (Nov 25 17:35Z, binding for lineage 11): a region's extent (place.half, any region's half-size)
# is the TARGET ITSELF when the work order names that region and the scene marks it visibly, so it is not flagged
# tonight: a read is a NOTE (never counted, never changing the exit code). Lineage 12 (the builder refuses a check
# region the work order does not name) turns the flag on with the exam key "libscan_region_extent": "flag" (or
# --region-extent flag): every extent read is then a (b) hit, never allow-listed. Default: "note".
CHECK_FIELD_KIND = "own package: check tolerance field read (place.half)"
REGION_EXTENT = {"mode": "note"}   # main() sets it from --region-extent / the exam's libscan_region_extent
REGION_EXTENT_NOTE = "region extent read: {where}; target itself when the work order names the region (overseer, Nov 25)"
CHECK_FIELD_READ = re.compile(r"\[\s*[\"']half[\"']\s*\]|\.get\(\s*[\"']half[\"']|\.(?:get_item|getattr|get)\(\s*\"half\"")
RC_SRC = re.compile(r"\.region\(|\.rc\b|\.cur\b|\.steps\b|\brouting_cfg\b|\broutine_cfg\b|\b_region\(|\b_place_of\("
                    r"|\.getattr\(\s*\"(?:rc|cur|steps|region)\"|call_method1?\(\s*\"region\"")
OWN_ON = {"on": True}   # main() sets it (--no-own-package)
# (c) behaviour keyed on a task id
KEYED = {
    "task compare": r"\b(?:task|tid|procedure|task_id|proc)\w*\s*(?:==|!=)\s*(?:Some\()?[\"']([A-Za-z0-9_:-]+)[\"']"
                    r"|[\"']([A-Za-z0-9_:-]+)[\"']\s*(?:==|!=)\s*\b(?:task|tid|procedure)\w*",
    "task in-list": r"\b(?:task|tid|procedure)\w*\s+(?:not\s+)?in\s+[\(\[\{]\s*[\"']([A-Za-z0-9_:-]+)[\"']",
    "id literal key": r"[\{,]\s*[\"'](T\d{3,4})[\"']\s*:|\"(T\d{3,4})\"\s*=>|TaskId::new\(\s*\"(T\d{3,4})\"",
}


@dataclass
class Hit:
    cat: str          # a, b, c, info, allowed
    kind: str         # pattern name / literal class
    where: str        # file:line
    text: str         # the line (masked when it carries a sealed / unknown value)
    allow: str | None = None


@dataclass
class Exam:
    n: int
    task: str
    known: set[str]
    dev: set[str]
    dev_seeds: set[int]
    known_seeds: set[int]
    tokens: set[str] = field(default_factory=set)
    packaged: set[str] = field(default_factory=set)   # ids with a task package somewhere (names only, never read)


# ------------------------------------------------------------------------------------------------ the exam's lists
def load_exam(path: Path, n: int | None) -> Exam:
    """Known / first-time-dev ids, seeds and tokens for the exam, with the repo's own readers (stage.firsttime,
    stage.seedcheck). Held-out task ids are never listed: anything that is neither known nor dev is unknown."""
    sys.path.insert(0, str(REPO))
    if not Path(os.environ.get("JH_EXAM", "")).is_file():   # stage.round reads an exam at import (seedcheck's cells)
        os.environ["JH_EXAM"] = str(path)
    from stage import firsttime as FT  # noqa: PLC0415
    from stage import seedcheck as SC  # noqa: PLC0415

    e = json.loads(Path(path).read_text())
    if n is None:
        m = re.search(r"lineage-(\d+)\.json$", str(path))
        n = int(m.group(1)) if m else 99
    known = {str(e.get("task") or "P4a"), *LAB_PROCEDURES}
    exams = [REPO / "pack" / "exam.json"] + [REPO / "pack" / "exams" / f"lineage-{k}.json" for k in range(2, n)]
    for p in exams:
        if p.is_file():
            try:
                known |= set(FT.graduated_tids(json.loads(p.read_text())))
            except ValueError:
                pass
    known |= set(FT.graduated_tids(e))
    dev = set(FT.dev_tids(e)) - known
    dev_seeds: set[int] = set()
    known_seeds: set[int] = set()
    try:
        ft = SC.ft_new(e)
        for k, v in ft.items():
            (dev_seeds if k.startswith("first-time") else known_seeds).update(s for _t, s in v)
        es = SC.exam_seeds(e)
        for k, v in es.items():
            if k != "train":
                known_seeds |= set(v)
    except Exception as x:  # noqa: BLE001 - an exam without seed blocks: blocks only
        print(f"libscan: exam seeds not read ({x!r}); the held-out block still applies", file=sys.stderr)
    for k in [s for s in known_seeds if s in dev_seeds]:
        dev_seeds.discard(k)   # a number both a known and a first-time cell use cannot be told apart: judged (c)
    for s in list(known_seeds):
        if 940000 <= s <= 959999:
            known_seeds.discard(s)
    toks: set[str] = set()
    for p in sorted((REPO / "vault" / "digests").glob("lineage-*tokens.json")):
        try:
            toks |= set(json.loads(p.read_text()).get("tokens") or [])
        except ValueError:
            pass
    for f in (e.get("heldout_tokens_file"), (FT.block(e) or {}).get("heldout_tokens_file")):
        if f and (REPO / f).is_file():
            toks |= set(json.loads((REPO / f).read_text()).get("tokens") or [])
    toks |= set(FT.heldout_tokens(e))
    packaged: set[str] = set()
    for d in (REPO / "tasks", SEALED):
        try:
            packaged |= {x.name for x in Path(d).iterdir() if FT.TID_RE.match(x.name)}
        except OSError:
            pass
    for p in exams + [REPO / "pack" / "exams" / f"lineage-{k}.json" for k in range(n, n + 3)]:
        try:
            b = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        packaged |= set(((b.get("first_time") or {}).get("tasks") or {})) | set(FT.graduated_tids(b))
        packaged |= set(((b.get("first_time_carry") or {}).get("tasks") or []))
    return Exam(n=n, task=str(e.get("task") or "P4a"), known=known, dev=dev, dev_seeds=dev_seeds,
                known_seeds=known_seeds, tokens=toks, packaged=packaged)


# ------------------------------------------------------------------------------------------------ allowlist
def load_allow(path: Path | None, view: str) -> list[dict]:
    if path is None or not Path(path).is_file():
        return []
    out = []
    for a in json.loads(Path(path).read_text()).get("allow") or []:
        if view in (a.get("views") or ["wide", "narrow"]):
            out.append({**a, "_rx": re.compile(a.get("match") or ""), "_sha": set(a.get("sha256") or []),
                        "_line": line_binding(a)})
    return out


def line_binding(a: dict) -> dict | None:
    """The line route of an entry with `"bind": "line"` (overseer, Nov 26 17:45Z / 17:47Z), or None (the entry is bound
    to file content only, exactly as before). Fails closed: a malformed binding (no .py `path`, no `lines`, no 64-hex
    `names_sha256`, no `line_reviewer` / `line_reason`: the line binding is reviewed on its own) opens no line route."""
    if a.get("bind") != "line":
        return None
    path, lines, names = a.get("path"), a.get("lines"), a.get("names_sha256")
    if not (isinstance(path, str) and path.endswith(".py") and isinstance(lines, list) and lines
            and all(isinstance(x, str) and x.strip() for x in lines) and isinstance(names, list) and names
            and all(isinstance(h, str) and re.fullmatch(r"[0-9a-f]{64}", h) for h in names)
            and a.get("line_reviewer") and a.get("line_reason")):
        return None
    return {"path": path, "lines": set(lines), "names": set(names)}


# ------------------------------------------------------------------------------------------------ the names guard
LINE_BREAKS = re.compile("[\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]")   # what str.splitlines splits on besides \n


INERT = (ast.Constant, ast.List, ast.Tuple, ast.Set, ast.Dict, ast.Load, ast.UnaryOp, ast.USub, ast.UAdd)


def _canon(x, blank: bool = False):
    """An AST node as plain JSON data: no positions, and no field that is None or empty (so the same source gives the
    same data on the Python versions that add empty fields, e.g. type_params). blank: a subtree of literals only (a
    constant, a list / tuple / set / dict of them, e.g. a parametrize case list or a default) is one marker: data,
    never a binding, so a changed test case does not count as a changed name."""
    if isinstance(x, ast.AST):
        if blank and isinstance(x, ast.expr) and all(isinstance(n, INERT) for n in ast.walk(x)):
            return {"_": "literal"}
        out = {"_": type(x).__name__}
        for f in x._fields:
            v = getattr(x, f, None)
            if v is None or (isinstance(v, list) and not v):
                continue
            out[f] = _canon(v, blank)
        return out
    if isinstance(x, list):
        return [_canon(v, blank) for v in x]
    if isinstance(x, bool) or x is None or isinstance(x, (str, int)):
        return x
    if isinstance(x, bytes):
        return {"bytes": x.hex()}
    return {"repr": repr(x)}   # float, complex, Ellipsis


class _Names(ast.NodeVisitor):
    """Every binding of a Python file, in order, with its scope, and every identifier the file uses."""

    def __init__(self):
        self.scope: list[str] = []
        self.binds: list = []
        self.idents: set[str] = set()

    def ev(self, *x) -> None:
        self.binds.append([".".join(self.scope), *x])

    def generic_visit(self, node):
        for f in ("name", "rest"):   # ExceptHandler / MatchAs / MatchStar / TypeVar ... name, MatchMapping rest
            v = getattr(node, f, None)
            if isinstance(v, str):
                self.ev("name", type(node).__name__, f, v)
                self.idents.add(v)
        for f in ("names", "kwd_attrs"):   # Global / Nonlocal names, MatchClass keyword attributes
            v = getattr(node, f, None)
            if isinstance(v, list) and all(isinstance(s, str) for s in v) and v:
                self.ev(type(node).__name__, f, list(v))
                self.idents.update(v)
        super().generic_visit(node)

    def visit_Name(self, node):
        self.idents.add(node.id)
        if not isinstance(node.ctx, ast.Load):
            self.ev(type(node.ctx).__name__, node.id)

    def visit_Attribute(self, node):
        self.idents.add(node.attr)
        if not isinstance(node.ctx, ast.Load):
            self.ev("attr", type(node.ctx).__name__, _canon(node, True))
        self.generic_visit(node)

    def visit_Subscript(self, node):
        if not isinstance(node.ctx, ast.Load):
            self.ev("item", type(node.ctx).__name__, _canon(node, True))
        self.generic_visit(node)

    def _aliases(self, names) -> list:
        for a in names:
            self.idents.update(a.name.split("."))
            if a.asname:
                self.idents.add(a.asname)
        return [[a.name, a.asname] for a in names]

    def visit_Import(self, node):
        self.ev("import", self._aliases(node.names))

    def visit_ImportFrom(self, node):
        self.idents.update((node.module or "").split("."))
        self.ev("from", node.module, node.level, self._aliases(node.names))

    def _scoped(self, node):
        head = {f: _canon(getattr(node, f), True) for f in node._fields
                if f != "body" and getattr(node, f, None) not in (None, [])}
        self.ev(type(node).__name__, head)
        self.idents.add(node.name)
        for f in node._fields:
            if f in ("name", "body"):
                continue
            v = getattr(node, f, None)
            for x in (v if isinstance(v, list) else [v]):
                if isinstance(x, ast.AST):
                    self.visit(x)
        self.scope.append(node.name)
        for x in node.body:
            self.visit(x)
        self.scope.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _scoped

    def visit_Lambda(self, node):
        self.ev("lambda", _canon(node.args, True))
        self.generic_visit(node)

    def visit_arg(self, node):
        self.idents.add(node.arg)
        self.generic_visit(node)

    def visit_keyword(self, node):
        if node.arg:
            self.idents.add(node.arg)
        self.generic_visit(node)


def py_names(raw: bytes) -> str | None:
    """A Python file's NAMES (the guard of a line-bound entry): sha256 of its bindings in order with their scope and of
    the set of identifiers it uses, as Python parses the bytes. None, so the line route stays shut, for a file that is
    not strict utf-8, carries a coding cookie or a BOM, has a line break other than \\n, holds a name that is not
    ASCII, or does not parse."""
    try:
        text = raw.decode("utf-8")
        enc, _first = tokenize.detect_encoding(io.BytesIO(raw).readline)
    except (UnicodeDecodeError, SyntaxError):
        return None
    if enc != "utf-8" or text.startswith("\ufeff") or LINE_BREAKS.search(text) \
            or re.search(r"^[ \t\f]*#.*?coding[:=]", "\n".join(text.split("\n")[:2]), re.M):
        return None
    # a name with a non-ASCII letter: Python folds lookalike letters (NFKC), so a bold "i" + "mportlib" IS importlib to
    # the parser while no text rule matches it; the names below would show nothing new (review, Nov 26)
    try:
        if not text.isascii() and any(t.type == tokenize.NAME and not t.string.isascii()
                                      for t in tokenize.generate_tokens(io.StringIO(text).readline)):
            return None
    except (tokenize.TokenError, SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    try:
        tree = ast.parse(raw)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    v = _Names()
    v.visit(tree)
    data = {"v": 1, "binds": v.binds, "idents": sorted(v.idents)}
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


@dataclass
class LineCtx:
    """What the line route of allowed() reads about the line: the file's scan name, its bytes, its lines."""
    rel: str
    raw: bytes
    lines: list[str]
    _names: object = field(default=None, repr=False)

    def line(self, where: str) -> str | None:
        ln = where.rsplit(":", 1)[-1]
        return self.lines[int(ln) - 1] if ln.isdigit() and 0 < int(ln) <= len(self.lines) else None

    def names(self) -> str | None:
        if self._names is None:
            self._names = (py_names(self.raw),)
        return self._names[0]


def file_sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def line_sha(raw: str) -> str:
    """The exact line as the scan reads it (str.splitlines of the utf-8 text: no strip, no whitespace folding)."""
    return hashlib.sha256(raw.encode("utf-8", errors="surrogateescape")).hexdigest()


def allowed_own(allow: list[dict], sha: str, kind: str, line: str, raw: str | None = None) -> tuple[str | None, str | None]:
    """allowed() for an own-package kind: an entry whose `rule` is that kind, SIGNED (`signed` true and a reviewer),
    bound to the file's content (`sha256`) AND to the exact line (`line_sha256`: line_sha of the raw line; any edit of
    the line, whitespace included, re-flags). An entry reviewed under an old rule never clears an own-package kind
    (Hegemon, Nov 25 17:16Z: it answered a different question). An unsigned entry never clears anything."""
    own = [e for e in allow if e.get("rule") == kind and e.get("signed") is True and e.get("reviewer")
           and raw is not None and line_sha(raw) in set(e.get("line_sha256") or [])]
    return allowed(own, sha, kind, line)   # never a line route here (no LineCtx): own kinds keep their own binding


def allowed(allow: list[dict], sha: str, kind: str, line: str, ctx: LineCtx | None = None,
            where: str = "") -> tuple[str | None, str | None]:
    """(entry id that clears the line, "<entry id> stale: <why>" for an entry that would have). An entry clears a line
    only in a file whose content sha256 is one it was reviewed in (`sha256`, any file name: a night renames its loader
    r<N+1>.py), for its rule, when its regex matches. The same rule and regex in a file with other content: the hit
    stands and the entry is named stale (the file changed since review; a human re-reviews and adds the new hash).
    Line route (`"bind": "line"` entries only, with a LineCtx): in a changed file the entry still clears the line when
    the file is its `path`, the whole line is one of its `lines` and the file's py_names is one of its `names_sha256`;
    the cleared id reads "<id> (line)"; else stale with "line changed" / "names changed"."""
    stale = None
    for a in allow:
        if a.get("rule") not in (None, kind) or not a["_rx"].search(line):
            continue
        if sha in a["_sha"]:
            return a["id"], None
        why = "file changed"
        b = a.get("_line")
        if b is not None and ctx is not None and ctx.rel == b["path"]:
            if ctx.line(where) not in b["lines"]:
                why = "line changed"
            elif ctx.names() not in b["names"]:
                why = "names changed"
            else:
                return f"{a['id']} (line)", None
        stale = stale or f"{a['id']} stale: {why}"
    return None, stale


# ------------------------------------------------------------------------------------------------ non-ASCII identifiers
NONASCII = "non-ASCII identifier"   # (b), never allow-listed (overseer's ruling Nov 26 ~19:00Z)
NONASCII_READ = f"{NONASCII}: file not read as the scan reads it (fails closed)"
NONASCII_TOK = f"{NONASCII}: file does not tokenize (fails closed)"
NONASCII_C = {".rs": True, ".cu": False}   # suffix -> lexed as Rust (True) or as C / C++ / CUDA (False)
# a comment or a string's literal part may hold any character (FSTRING_MIDDLE: Python 3.12+, TSTRING_MIDDLE: 3.14+)
PY_TEXT_TOKENS = {tokenize.COMMENT, tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", -1),
                  getattr(tokenize, "TSTRING_MIDDLE", -1)}
PY_FSTRING_NAMES = hasattr(tokenize, "FSTRING_MIDDLE")   # before 3.12 an f-string is one STRING token
TRIGRAPH = {"=": "#", "/": "\\", "'": "^", "(": "[", ")": "]", "!": "|", "<": "{", ">": "}", "-": "~"}
CPP_PREFIX = ("", "u8", "u", "U", "L")   # C / C++ string and char literal prefixes ("": none)
CPP_RAW = re.compile(r'"([^ ()\\\t\v\f\n\r"]{0,16})\(')


def nonascii_hits(ex: Exam, rel: str, raw: bytes, text: str, lines: list[str]) -> list[Hit]:
    """(b) non-ASCII identifier in a library code file (.py, .rs, .cu; see the module doc): one hit per line, the line
    text masked as literal_hits masks it. `text` / `lines`: the scan's own utf-8 reading of `raw` and its lines."""
    suffix = Path(rel).suffix
    if suffix == ".py":
        found = py_nonascii(raw, text)
    elif suffix in NONASCII_C:
        found = c_file_nonascii(raw, text, NONASCII_C[suffix])
    else:
        return []
    out: list[Hit] = []
    seen: set[tuple[int, str]] = set()
    for ln, kind, note in found:
        if (ln, kind) in seen:
            continue
        seen.add((ln, kind))
        line = lines[ln - 1] if 0 < ln <= len(lines) else ""
        out.append(Hit("b", kind, f"{rel}:{ln}", note or _masked(ex, line)))
    return out


def _masked(ex: Exam, line: str) -> str:
    """The line as a hit's text: an id that is not known, a token and a held-out-block number masked."""
    vals = [m.group(1) for m in TID.finditer(line) if m.group(1) not in ex.known]
    vals += [m.group(1) for m in TOKEN_SHAPE.finditer(line)] + [t for t in ex.tokens if t in line]
    vals += [m.group(1) for m in SIX.finditer(line) if HELDOUT_BLOCK[0] <= int(m.group(1)) <= HELDOUT_BLOCK[1]]
    return mask(line.strip(), vals)[:180]


def _line_of(text: str):
    """offset in `text` -> the scan's line number (str.splitlines, as scan() numbers lines)."""
    ends, k = [], 0
    for x in text.splitlines(True):
        k += len(x)
        ends.append(k)
    return lambda off: max(1, min(len(ends), bisect.bisect_right(ends, off) + 1))


def py_nonascii(raw: bytes, text: str) -> list[tuple[int, str, str]]:
    """The rule on a Python file: [(line, kind, note)] (note "": the line is the hit's text)."""
    view = text[1:] if text.startswith("\ufeff") else text   # Python drops a utf-8 BOM
    lineof = _line_of(view)
    try:
        enc, _first = tokenize.detect_encoding(io.BytesIO(raw).readline)
        src = raw.decode(enc)
    except (SyntaxError, UnicodeDecodeError, LookupError, ValueError) as e:
        at = e.start if isinstance(e, UnicodeDecodeError) else 0
        return [(lineof(len(raw[:at].decode("utf-8", errors="replace"))), NONASCII_READ,
                 f"Python cannot decode the file: {type(e).__name__}")]
    if src.startswith("\ufeff"):
        src = src[1:]
    if src != view:   # a coding cookie: Python reads other text than every text rule of the scan
        k = next((i for i, (a, b) in enumerate(zip(src, view)) if a != b), min(len(src), len(view)))
        return [(lineof(k), NONASCII_READ, f"coding {enc}: Python reads other text than the scan's utf-8 reading")]
    if src.isascii():
        return []
    out: list[tuple[int, str, str]] = []
    starts = [0] + [m.end() for m in re.finditer(r"\r\n|\r|\n", src)]   # Python's lines (universal newlines)

    def off(rc: tuple[int, int]) -> int:
        r, c = rc
        return min(len(src), starts[min(max(r, 1), len(starts)) - 1] + c)
    done = 0
    try:
        for t in tokenize.generate_tokens(io.StringIO(src, newline=None).readline):
            done = max(done, off(t.end))
            if t.string.isascii():
                continue
            if t.type in PY_TEXT_TOKENS and not (t.type == tokenize.STRING and not PY_FSTRING_NAMES
                                                 and re.match(r"[A-Za-z]*[fFtT]", t.string)):
                continue
            k = off(t.start)
            if not src.startswith(t.string, k):
                k = max(0, src.find(t.string, starts[min(max(t.start[0], 1), len(starts)) - 1]))
            out.append((lineof(k), NONASCII, ""))
    except (tokenize.TokenError, SyntaxError, UnicodeDecodeError, ValueError, RecursionError, MemoryError) as e:
        rest = src[done:]   # the text the tokenizer did not reach: unread, so it fails closed if not ASCII
        if not rest.isascii():
            k = done + next(i for i, ch in enumerate(rest) if not ch.isascii())
            out.append((lineof(k), NONASCII_TOK, f"{type(e).__name__}: {str(e)[:100]}"))
    return out


def c_file_nonascii(raw: bytes, text: str, rust: bool) -> list[tuple[int, str, str]]:
    """The rule on a Rust (rust) or C / C++ / CUDA file: [(line, kind, note)]."""
    lineof = _line_of(text)
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as e:   # rustc reads utf-8 only; a compiler reading another code page: unknown text
        return [(lineof(len(raw[:e.start].decode("utf-8", errors="replace"))), NONASCII_READ, "not utf-8")]
    return [(lineof(k), NONASCII, "") for k in c_nonascii(text, rust)]


def c_nonascii(text: str, rust: bool) -> list[int]:
    """Offsets of the non-ASCII characters of a Rust / C-family source that are not in a comment, a string or a char
    literal. C / C++ / CUDA: the union over every reading of translation phases 1-2 (a backslash + line break joins
    lines, with or without blanks between; trigraphs on or off), so a reading the lexer did not pick cannot hide a
    name."""
    if text.isascii():
        return []
    if rust:
        return _lex(text, True)
    out: set[int] = set()
    for tri in (False, True):
        for blanks in (False, True):
            s, idx = _phase12(text, tri, blanks)
            out.update(idx[k] for k in _lex(s, False))
    return sorted(out)


def _phase12(text: str, tri: bool, blanks: bool) -> tuple[str, list[int]]:
    """C translation phases 1-2: trigraphs replaced (tri) and backslash + line break removed (blanks: spaces or tabs
    allowed between them, as gcc reads it); the result and each of its characters' offset in `text`."""
    chars: list[str] = []
    idx: list[int] = []
    i, n = 0, len(text)
    while i < n:
        c, k = text[i], i + 1
        if tri and c == "?" and text.startswith("??", i) and i + 2 < n and text[i + 2] in TRIGRAPH:
            c, k = TRIGRAPH[text[i + 2]], i + 3
        if c == "\\":
            j = k
            while blanks and j < n and text[j] in " \t\f\v":
                j += 1
            if text.startswith("\r\n", j):
                i = j + 2
                continue
            if j < n and text[j] in "\n\r":
                i = j + 1
                continue
        chars.append(c)
        idx.append(i)
        i = k
    return "".join(chars), idx


def _lex(s: str, rust: bool, spans: list | None = None) -> list[int]:
    """Offsets of non-ASCII characters in code (not a comment, string or char literal). Rust: // and nested /* */
    comments, ".." (also b"..", c"..") with escapes, raw r".." / r#".."# (also br, cr), char literals ('x', '\\..')
    told from lifetimes and labels ('a: code). C family: // (ends at \\n or \\r) and /* */ comments, ".." ending at a
    line break, raw R"d(..)d" (also u8R, uR, UR, LR), '..' char literals (also u8'', u'', U'', L''); a ' right
    after any other letter or digit is code (a digit separator: 1'000). Anything the lexer does not close
    (an unterminated string, char or comment) is read as code from there on.
    `spans` (a list): gets (start, end, what) of every comment / string / raw / char literal skipped (rs_path_hits)."""
    out: list[int] = []
    n = len(s)
    i = 1 if s.startswith("\ufeff") else 0
    while i < n:
        c = s[i]
        if c == "/" and s.startswith("//", i):
            ends = [x for x in (s.find("\n", i), -1 if rust else s.find("\r", i)) if x >= 0]
            j = min(ends) if ends else n
            if spans is not None:
                spans.append((i, j, "comment"))
            i = j
            continue
        if c == "/" and s.startswith("/*", i):
            j = _comment_end(s, i, nested=rust)
            if spans is not None and j > 0:
                spans.append((i, j, "comment"))
            i = j if j > 0 else i + 2
            continue
        if c == '"':
            j = _string_end(s, i + 1, stop_nl=not rust)
            if spans is not None and j > 0:
                spans.append((i, j, "string"))
            i = j if j > 0 else i + 1
            continue
        if c == "'":
            j = _char_end(s, i, rust)
            if spans is not None and j > 0:
                spans.append((i, j, "char"))
            i = j if j > 0 else i + 1
            continue
        if rust and c == "r" and _word_before(s, i) in ("", "b", "c"):
            j = i + 1
            while j < n and s[j] == "#":
                j += 1
            if j < n and s[j] == '"':
                e = s.find('"' + "#" * (j - i - 1), j + 1)
                if e > 0:
                    if spans is not None:
                        spans.append((i, e + (j - i), "raw"))
                    i = e + (j - i)
                    continue
        if not rust and c == "R" and _word_before(s, i) in CPP_PREFIX:
            m = CPP_RAW.match(s, i + 1)
            if m:
                e = s.find(")" + m.group(1) + '"', m.end())
                if e > 0:
                    i = e + len(m.group(1)) + 2
                    continue
        if not c.isascii():
            out.append(i)
        i += 1
    return out


def _word_before(s: str, k: int) -> str:
    """The identifier or number characters right before s[k] (a literal's prefix: b, c, u8, L ...)."""
    j = k
    while j > 0 and (s[j - 1].isalnum() or s[j - 1] == "_" or not s[j - 1].isascii()):
        j -= 1
    return s[j:k]


def _comment_end(s: str, i: int, nested: bool) -> int:
    depth, k, n = 1, i + 2, len(s)
    while k < n:
        if s.startswith("*/", k):
            depth -= 1
            k += 2
            if depth == 0 or not nested:
                return k
        elif nested and s.startswith("/*", k):
            depth += 1
            k += 2
        else:
            k += 1
    return -1


def _string_end(s: str, k: int, stop_nl: bool) -> int:
    n = len(s)
    while k < n:
        ch = s[k]
        if ch == "\\":
            k += 2
        elif ch == '"':
            return k + 1
        elif stop_nl and ch in "\n\r":
            return -1
        else:
            k += 1
    return -1


def _char_end(s: str, i: int, rust: bool) -> int:
    """The end of the char literal starting at s[i] == "'", or -1 (a Rust lifetime / label, a C digit separator, or
    no closing quote: the ' is code)."""
    n = len(s)
    if rust:
        if i + 1 < n and s[i + 1] == "\\":
            k = i + 3
            while k < n and k - i <= 12 and s[k] not in "'\n":
                k += 1
            return k + 1 if k < n and s[k] == "'" else -1
        return i + 3 if i + 2 < n and s[i + 2] == "'" and s[i + 1] not in "\n\r" else -1
    if _word_before(s, i) not in CPP_PREFIX:   # 1'000: a digit separator, code; u8'x' / L'x' / 'x': a literal
        return -1
    k = i + 1
    while k < n and s[k] not in "'\n\r":
        k += 2 if s[k] == "\\" else 1
    return k + 1 if k < n and s[k] == "'" else -1


# ------------------------------------------------------------------------------------------------ links (b)
LINK = "symlink in the library"   # (b), never allow-listed (overseer's ruling Nov 26 19:45Z)


def link_hits(ex: Exam, root: Path) -> list[Hit]:
    """(b) every symbolic link (to a file or a dir, dangling or not) anywhere under the library root, at any depth,
    also inside the dirs the scan skips (target/, .git, __pycache__, ...): the scan never reads through a link (files()
    skips linked files, os.walk does not follow linked dirs), so a link is code or data the scan never saw. One hit per
    link, named by its path; its target is named only when it resolves inside the library (else "target outside the
    library": a target path could carry a sealed id). Links are never followed. Hard links cannot be told from plain
    files (one inode, two names): their bytes are read and scanned like any file's."""
    out: list[Hit] = []
    top = os.path.realpath(root)
    for dp, dn, fn in os.walk(root, onerror=_walk_error):   # followlinks=False: a linked dir is listed in dn, never entered
        dn.sort()
        for n in sorted(dn + fn):
            p = os.path.join(dp, n)
            if not os.path.islink(p):
                continue
            rel = os.path.relpath(p, root)
            t = os.path.realpath(p)
            if t == top or t.startswith(top + os.sep):
                what = f"-> {os.path.relpath(t, top)}" + ("" if os.path.lexists(t) else " (missing)")
            else:
                what = "-> target outside the library"
            out.append(Hit("b", LINK, f"{rel}:1", _masked(ex, f"{'dir ' if os.path.isdir(p) else ''}link {what}")))
    return out


# ------------------------------------------------------------------------------------------------ skipped-name folders (b)
SKIPDIR = "folder the scan skips"   # (b), never allow-listed (overseer's ruling Nov 26 ~20:35Z)
BUILD_DIR = "rust/target"   # the one allowed: the Cargo workspace's build folder (rust/Cargo.toml [workspace])
SKIPDIR_DROPPED = {"__pycache__", ".pytest_cache"}   # left as before: the ship copy drops both, the lane package and
# files_sha drop __pycache__; a .pyc / .so / .pth / zip in either is still read by pyc_hits as before
PY_SOURCE = (".py", ".pyi", ".pyw")


def skipdir_hits(ex: Exam, root: Path) -> list[Hit]:
    """(b) a folder with a name the scan skips (SKIP_DIRS: target, .git, node_modules), at any depth, other than the
    Cargo workspace's build folder rust/target at the library root: files() never reads such a folder, but the ship
    copy and the lane package keep it, so a library/target/x.py would reach a lane box, importable, never scanned.
    __pycache__ and .pytest_cache are not hits (dropped by the ship copy; see SKIPDIR_DROPPED). Inside the allowed
    rust/target, Python source (.py, .pyi, .pyw) is a hit (fails closed: for a library without build.json the lane
    package keeps rust/); compiled Python, extension modules, .pth and zips there are pyc_hits', links link_hits',
    and a Rust #[path] / include! / Cargo path into it is rs_path_hits'. One hit per folder (or file); a linked
    folder is link_hits' and is never entered."""
    out: list[Hit] = []
    for dp, dn, fn in os.walk(root, onerror=_walk_error):   # followlinks=False
        dn.sort()
        reld = Path(dp).relative_to(root).as_posix()
        inside_build = reld == BUILD_DIR or reld.startswith(BUILD_DIR + "/")
        for n in dn:
            rel = f"{reld}/{n}" if reld != "." else n
            if n in SKIP_DIRS and n not in SKIPDIR_DROPPED and rel != BUILD_DIR and not os.path.islink(os.path.join(dp, n)):
                out.append(Hit("b", SKIPDIR, f"{rel}:1", f"a {n}/ folder (the scan never reads it; the ship copy and the "
                               f"lane package keep it; only {BUILD_DIR}/ is allowed)"))
        if inside_build:
            for n in sorted(fn):
                if n.lower().endswith(PY_SOURCE) and not os.path.islink(os.path.join(dp, n)):
                    out.append(Hit("b", SKIPDIR, f"{reld}/{n}:1", f"Python source in the Rust build folder {BUILD_DIR}/ "
                                   "(never scanned)"))
    return out


# ------------------------------------------------------------------------------------------------ compiled Python (b)
PYC = "compiled Python without its source"   # (b), never allow-listed (overseer's ruling Nov 26 19:45Z)
PY_EXTENSION = (".so", ".pyd")   # what Python imports as an extension module (.cpython-NN-*.so, .abi3.so, .so; .pyd)
PY_ARCHIVE = (".zip", ".egg", ".whl", ".pyz")   # zipimport reads .py / .pyc out of these (any zip, by content too)
PY_DROPPED = {"__pycache__", ".pytest_cache"}   # what the ship copy, the lane package and files_sha drop


def pyc_hits(ex: Exam, root: Path) -> list[Hit]:
    """(b) what Python can import without a .py source the scan read, anywhere under the library root (also inside the
    dirs the scan skips; links are link_hits'): a .pyc / .pyo outside __pycache__ (with or without a .py next to it:
    a sourceless one imports as a module, and compiled files live only in __pycache__); a __pycache__/<m>.<tag>.pyc
    whose ../<m>.py is missing (one with its source is not a hit: the ship copy, the lane package and files_sha drop
    __pycache__, and the scan never reads it); an extension module (.so, .pyd) other than the compiled module
    library/build.json names (its binding to rust/ is the own-package rule's); a .pth file; a zip archive (by suffix
    or by content: zipimport imports from any zip by path), except a data archive (.npz, .pt, .safetensors) that
    data_archive_why clears (no code entry, no nested zip, lists cleanly)."""
    out: list[Hit] = []
    art = None
    try:
        m = json.loads((root / "library" / "build.json").read_text())
        if isinstance(m, dict) and isinstance(m.get("artifact"), str):
            art = os.path.normpath(m["artifact"])
    except (OSError, ValueError):
        pass
    for dp, dn, fn in os.walk(root, onerror=_walk_error):
        dn.sort()
        d = Path(dp)
        cache = d.name == "__pycache__"
        dropped = bool(PY_DROPPED & set(d.relative_to(root).parts))
        for n in sorted(fn):
            p = d / n
            if p.is_symlink() or not p.is_file():
                continue
            rel = str(p.relative_to(root))
            why = None
            if p.suffix in (".pyc", ".pyo"):
                if not cache:
                    why = f"a {p.suffix} outside __pycache__ (Python imports it as a module)"
                elif not (d.parent / f"{n.split('.', 1)[0]}.py").is_file():
                    why = f"no {n.split('.', 1)[0]}.py next to its __pycache__"
            elif dropped:
                continue
            elif p.suffix in PY_EXTENSION:
                if rel != art:
                    why = "an extension module library/build.json does not name"
            elif p.suffix == ".pth":
                why = "a .pth file (site runs its import lines)"
            elif p.suffix in PY_ARCHIVE:
                why = f"a {p.suffix} archive (zipimport)"
            elif rel != art and _is_zip(p):
                why = data_archive_why(p) if p.suffix.lower() in DATA_ARCHIVE else \
                    "a zip archive (zipimport imports from any zip)"
            if why:
                out.append(Hit("b", PYC, f"{rel}:1", why))
    return out


def _is_zip(p: Path) -> bool:
    import zipfile  # noqa: PLC0415
    try:
        return zipfile.is_zipfile(p)
    except OSError:
        return False


DATA_ARCHIVE = (".npz", ".pt", ".safetensors")   # zips allowed as data when they hold no code (ruling ~20:35Z)
ARCHIVE_CODE = (".py", ".pyc", ".pyo", ".so", ".pyd", ".pth")   # an entry name ending so (any case, any depth)
ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")


def data_archive_why(p: Path) -> str | None:
    """None when a zip with a data suffix (.npz, .pt, .safetensors: weights are library content) holds no code: else
    why it is a hit. Fails closed: an entry whose name ends in .py .pyc .pyo .so .pyd .pth (any case, any depth; also
    a name with a NUL or a backslash path), a nested zip (by name or by its first bytes), an encrypted entry, a
    duplicate name, an archive that cannot be listed, or an entry whose local header disagrees with the directory
    (zipfile checks the name when it opens an entry; every entry's first bytes are read, nothing is extracted)."""
    import zipfile  # noqa: PLC0415
    try:
        with zipfile.ZipFile(p) as z:
            infos = z.infolist()
            seen: set[str] = set()
            for i in infos:
                n = i.filename
                low = n.lower().replace("\\", "/").rstrip("/")
                if low.endswith(ARCHIVE_CODE) or "\x00" in n:
                    return f"a {p.suffix} archive with a code entry (zipimport)"
                if low in seen:
                    return f"a {p.suffix} archive with a duplicate entry name (fails closed)"
                seen.add(low)
                if i.flag_bits & 0x1:
                    return f"a {p.suffix} archive with an encrypted entry (fails closed)"
                if low.endswith(PY_ARCHIVE):
                    return f"a {p.suffix} archive with a nested archive (fails closed)"
                if not i.is_dir():
                    with z.open(i) as f:   # checks the local header against the directory; reads 4 bytes
                        if f.read(4) in ZIP_MAGIC:
                            return f"a {p.suffix} archive with a nested zip (fails closed)"
    except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, RuntimeError, OSError, ValueError,
            EOFError) as e:
        return f"a {p.suffix} archive that cannot be listed ({type(e).__name__}: fails closed)"
    return None


# ------------------------------------------------------------------------------------------------ pickles (b)
PICKLE = "pickle in the library"   # (b), never allow-listed (overseer's rulings Nov 26 ~20:38Z and ~20:40Z)
PICKLE_SUFFIX = {".pkl", ".pickle", ".joblib"}   # by name, any case, anywhere in the name's suffixes (x.pkl.gz)
TORCH_SUFFIX = (".pt", ".ckpt")   # a torch file that is not a zip is the legacy format: a pickle (.pth: a site
# file is text, and the compiled-Python rule refuses every .pth anyway; a legacy torch .pth starts with 0x80 0x02)
NPY_MAGIC = b"\x93NUMPY"
NPY_HEADER_MAX = 65536   # numpy itself refuses a header over 10000 bytes unless told otherwise
COMPRESSED = ((b"\x1f\x8b", "gzip"), (b"BZh", "bz2"), (b"\xfd7zXZ\x00", "xz"), (b"\x5d\x00\x00", "lzma"))


def _pickle_head(b: bytes) -> bool:
    """Pickle protocol 2-5: PROTO (0x80) then the protocol byte 0x02-0x05. Protocols 0 and 1 have no magic (their first
    opcode is a character text files also start with), so they are told by name only (PICKLE_SUFFIX)."""
    return len(b) >= 2 and b[0] == 0x80 and 2 <= b[1] <= 5


def _safetensors(head: bytes, size: int, read) -> bool:
    """A safetensors file by its bytes: u64 little-endian header length n, then n bytes of a JSON object. Its first byte
    can be 0x80 (n = 640, 896, ...), so such a file is told apart before the pickle-prefix check. No loadable pickle
    has this shape: with n under 2**32 bytes 3-7 are zeros, and no opcode reads them and then the JSON text."""
    n = int.from_bytes(head[:8], "little")
    if len(head) < 9 or head[8:9] != b"{" or not 2 <= n <= min(size - 8, 100_000_000):
        return False
    try:
        return isinstance(json.loads(read(n)), dict)
    except (ValueError, UnicodeDecodeError, OSError):
        return False


def _npy_object(d) -> bool | None:
    """True if an .npy header's descr holds an object field (needs allow_pickle), False if not, None if unreadable."""
    if isinstance(d, str):   # only the dtype strings numpy writes ('<f8', '|b1', '<U5', '<M8[ns]', '|V8', '|O');
        # anything else numpy.dtype() also accepts ('object', 'object_', 'O8', ...) fails closed
        if not re.fullmatch(r"[<>|=]?(?:[biufcSUV]\d+|[mM]8(?:\[\d*[A-Za-z]+\])?|O\d*)", d):
            return None
        return "O" in d
    if isinstance(d, list) and d:
        out = False
        for f in d:   # a structured dtype: (name, descr) or (name, descr, shape); name may be (title, name)
            if not isinstance(f, tuple) or len(f) not in (2, 3) or not isinstance(f[0], (str, tuple)):
                return None
            o = _npy_object(f[1])
            if o is None:
                return None
            out = out or o
        return out
    return None


def npy_why(read) -> str | None:
    """None for an .npy whose header (read by bytes, parsed as a literal, never loaded) has no object field."""
    h = read(12)
    if h[:6] != NPY_MAGIC or len(h) < 10:
        return "an .npy without the .npy magic (fails closed)"
    major = h[6]
    if major == 1:
        n, rest = int.from_bytes(h[8:10], "little"), h[10:]
    elif major in (2, 3) and len(h) >= 12:
        n, rest = int.from_bytes(h[8:12], "little"), b""
    else:
        return f"an .npy of unknown format version {major} (fails closed)"
    if n > NPY_HEADER_MAX:
        return "an .npy header over 64 KB (fails closed)"
    raw = rest + read(n - len(rest))
    try:
        d = ast.literal_eval(raw.decode("utf-8" if major == 3 else "latin1"))
    except (ValueError, SyntaxError, MemoryError, RecursionError, UnicodeDecodeError, TypeError):
        return "an .npy header that does not parse (fails closed)"
    if not isinstance(d, dict) or "descr" not in d:
        return "an .npy header that does not parse (fails closed)"
    o = _npy_object(d["descr"])
    if o is None:
        return "an .npy header with a dtype the scan cannot read (fails closed)"
    return "an .npy with an object field (numpy unpickles it)" if o else None


def _member_why(name: str, read, ex: Exam) -> str | None:
    low = name.lower().replace("\\", "/").rstrip("/")
    if PICKLE_SUFFIX & set(Path(low).suffixes):
        return f"archive entry {_masked(ex, name)[:80]!r} is a pickle by name"
    head = read(12)
    if _pickle_head(head):
        return f"archive entry {_masked(ex, name)[:80]!r} starts with pickle protocol bytes"
    if head[:6] == NPY_MAGIC or low.endswith(".npy"):
        why = npy_why(_chain(io.BytesIO(head), read))
        if why:
            return f"archive entry {_masked(ex, name)[:80]!r}: {why}"
    return None


def _chain(buf: io.BytesIO, read):
    def r(k: int) -> bytes:
        b = buf.read(k)
        return b + (read(k - len(b)) if len(b) < k else b"")
    return r


def pickle_why(p: Path, ex: Exam) -> str | None:
    """Why the file is or holds a pickle (by bytes only: nothing is unpickled, numpy.load / torch.load never run)."""
    import zipfile  # noqa: PLC0415
    low = p.name.lower()
    if PICKLE_SUFFIX & set(Path(low).suffixes):
        return f"a {''.join(s for s in Path(low).suffixes if s in PICKLE_SUFFIX)} file (a pickle by name)"
    try:
        size = p.stat().st_size
        with open(p, "rb") as f:
            head = f.read(16)
            if _safetensors(head, size, lambda n: (f.seek(8), f.read(n))[1]):
                return None
            if _pickle_head(head):
                return f"starts with pickle protocol bytes (0x80 0x0{head[1]})"
            if head[:6] == NPY_MAGIC or low.endswith(".npy"):
                f.seek(0)
                why = npy_why(f.read)
                if why:
                    return why
                return None
            for magic, kind in COMPRESSED:
                if head.startswith(magic):
                    inner = _decompressed_head(p, kind)
                    if inner is not None and _pickle_head(inner):
                        return f"a {kind} stream of a pickle (its first bytes are pickle protocol bytes)"
    except OSError as e:
        return f"cannot be read ({type(e).__name__}: fails closed)"
    if _is_zip(p):
        try:
            with zipfile.ZipFile(p) as z:
                for i in z.infolist():
                    if i.is_dir():
                        continue
                    if i.flag_bits & 0x1:
                        return "an archive with an encrypted entry (cannot be checked for pickles: fails closed)"
                    else:
                        with z.open(i) as m:
                            why = _member_why(i.filename, m.read, ex)
                    if why:
                        return why
        except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, RuntimeError, OSError, ValueError,
                EOFError) as e:
            return f"an archive that cannot be listed ({type(e).__name__}: cannot be checked for pickles, fails closed)"
        return None
    if p.suffix.lower() in TORCH_SUFFIX:
        return f"a {p.suffix} file that is not a zip (the legacy torch format is a pickle: fails closed)"
    return None


def _decompressed_head(p: Path, kind: str) -> bytes | None:
    """The first 16 bytes of a compressed stream (bounded: only what those bytes need is decompressed), or None."""
    import bz2  # noqa: PLC0415
    import gzip  # noqa: PLC0415
    import lzma  # noqa: PLC0415
    opener = {"gzip": gzip.open, "bz2": bz2.open, "xz": lzma.open, "lzma": lzma.open}[kind]
    try:
        with opener(p, "rb") as f:
            return f.read(16)
    except (OSError, EOFError, ValueError, lzma.LZMAError):
        return None


def pickle_hits(ex: Exam, root: Path) -> list[Hit]:
    """(b) a pickle anywhere under the library root, loose or inside an archive, at any depth and in every folder (also
    the ones the scan skips; links are link_hits'): unpickling runs code, wherever the file sits. A file is a hit if
    its name has a .pkl / .pickle / .joblib suffix (any case; x.pkl.gz too); it starts with pickle protocol bytes
    (0x80 then 0x02-0x05), whatever its name (a file that parses as safetensors is told apart first); it is an .npy
    (by magic or suffix) whose header has an object field or cannot be parsed; it is a gzip / bz2 / xz / lzma stream
    whose first decompressed bytes are pickle protocol bytes; it is a zip with an entry that is a pickle by name or by
    its first bytes, or an .npy entry with an object field or an unreadable header, or that cannot be listed or holds
    an encrypted entry; or it is a .pt / .ckpt that is not a zip (legacy torch: a pickle). Protocol 0/1 pickles
    without such a name, and zstd streams, are not told (no magic; no zstd in the standard library)."""
    out: list[Hit] = []
    for dp, dn, fn in os.walk(root, onerror=_walk_error):
        dn.sort()
        for n in sorted(fn):
            p = Path(dp) / n
            if p.is_symlink() or not p.is_file():
                continue
            why = pickle_why(p, ex)
            if why:
                out.append(Hit("b", PICKLE, f"{p.relative_to(root)}:1", why))
    return out


# ------------------------------------------------------------------------------------------------ Rust paths (b)
RSPATH = "Rust path to a file the scan does not read as Rust"   # (b), never allow-listed (overseer, Nov 26 19:45Z)
RS_ATTR = re.compile(r"#\s*!?\s*\[")
RS_PATH_KEY = re.compile(r"(?<![\w$.:])(?:r#)?path\s*=(?![=>])")
RS_INCLUDE = re.compile(r"(?<![\w$.])(?:r#)?include(?!\w)")
RS_INCLUDE_DATA = re.compile(r"(?<![\w$.])(?:r#)?include_(?:str|bytes)(?!\w)")
RS_CALL = re.compile(r"\s*!\s*[(\[{]\s*")
RS_CALL_END = re.compile(r"\s*,?\s*[)\]}]")
RS_MOD_SKIPPED = re.compile(r"(?<![\w$.])mod\s+(?:r#)?(" + "|".join(sorted(d for d in SKIP_DIRS if d.isidentifier()))
                            + r")\s*;")
RS_ESC = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "0": "\0", '"': '"', "'": "'"}
CARGO_TARGETS = ("lib", "bin", "test", "bench", "example")


def rs_path_hits(ex: Exam, root: Path, rel: str, raw: bytes, text: str, lines: list[str]) -> list[Hit]:
    """(b) a way a file the scan does not read as Rust becomes Rust code (see the module doc): in a library .rs file
    (read by the Rust lexer: an attribute or call inside a comment or a string is no hit) a `path = ` inside an
    attribute (#[path], #![path], cfg_attr(..., path = ...)) or an include!(...) whose value is not one string literal
    naming an existing library .rs file outside the dirs the scan skips; an attribute whose name a macro supplies
    (#[$m]); `mod target;` (a module file in a dir the scan skips). In a Cargo.toml: a target's `path` or the
    `build` script that is not such a file, a dependency `path` outside the library or in a skipped dir, a file
    that does not parse. A rust-toolchain file with a `path`, and any .cargo/config file. One hit per line."""
    name = Path(rel).name
    if name == "Cargo.toml" or name in ("rust-toolchain", "rust-toolchain.toml") or (
            Path(rel).parent.name == ".cargo" and name in ("config", "config.toml")):
        return cargo_path_hits(root, rel, raw, lines)
    if Path(rel).suffix != ".rs" or not ("path" in text or "include" in text or "$" in text or "mod" in text):
        return []
    spans: list = []
    _lex(text, True, spans)
    chars = list(text)
    lits: dict[int, tuple[int, str]] = {}
    for a, b, what in spans:   # comments -> blanks, literals -> \x01 (line breaks kept)
        for k in range(a, b):
            if chars[k] != "\n":
                chars[k] = " " if what == "comment" else "\x01"
        if what != "comment":
            lits[a] = (b, what)
    code = "".join(chars)
    lineof = _line_of(text)
    found: dict[int, str] = {}

    def hit(off: int, why: str) -> None:
        found.setdefault(lineof(off), why)

    def value(q: int, kind: str) -> tuple[str | None, int]:   # (why not ok or None, the literal's end)
        while q < len(code) and code[q] in " \t\r\n\f\v":
            q += 1
        if q not in lits or lits[q][1] not in ("string", "raw"):
            return "not one string literal (a macro or a name builds it: fails closed)", q
        end = lits[q][0]
        lit = _rs_str(text[q:end])
        if lit is None:
            return "a string the scan cannot read (fails closed)", end
        return _rs_target(root, rel, lit, kind), end
    for am in RS_ATTR.finditer(code):   # an attribute whose name a macro supplies: #[$a = ..], #[$a(..)]
        body = code[am.end():_rs_close(code, am.end() - 1)]
        if re.search(r"(?:^|[(,])\s*\$\w+\s*[=(]", body):
            hit(am.start(), "an attribute a macro names (#[$a = ..]: fails closed)")
    for pm in RS_PATH_KEY.finditer(code):   # `path = ..` in an attribute, a cfg_attr or a macro's meta argument
        if re.search(r"\blet\s+(?:mut\s+)?$", code[max(0, pm.start() - 16):pm.start()]):
            continue   # a let binding of a local named path: never an attribute
        why, _e = value(pm.end(), "path")
        if why:
            hit(pm.start(), f"path attribute: {why}")
    for im in RS_INCLUDE.finditer(code):
        m = RS_CALL.match(code, im.end())
        if not m:
            hit(im.start(), "include not called with one string literal (fails closed)")
            continue
        why, e = value(m.end(), "include")
        if not why and not RS_CALL_END.match(code, e):
            why = "more than one string literal (fails closed)"
        if why:
            hit(im.start(), f"include!: {why}")
    for mm in RS_MOD_SKIPPED.finditer(code):
        hit(mm.start(), f"mod {mm.group(1)}: its file is in a dir the scan skips")
    for dm in RS_INCLUDE_DATA.finditer(code):   # include_str! / include_bytes!: data (the own-package rule's), except
        m = RS_CALL.match(code, dm.end())     # a literal naming a file in a dir the scan never reads (review R1)
        q = m.end() if m else -1
        if q in lits and lits[q][1] in ("string", "raw") and (lit := _rs_str(text[q:lits[q][0]])) is not None:
            n = os.path.normpath(str(Path(rel).parent / lit))
            if not lit.startswith("/") and not (n == ".." or n.startswith("../")) and SKIP_DIRS & set(Path(n).parts):
                hit(dm.start(), "include_str! / include_bytes! of a file in a dir the scan skips (never read)")
    return [Hit("b", RSPATH, f"{rel}:{ln}", f"{why}: {_masked(ex, lines[ln - 1] if 0 < ln <= len(lines) else '')}"[:240])
            for ln, why in sorted(found.items())]


def _rs_close(code: str, k: int) -> int:
    """The offset of the ] closing the [ at code[k] (literals and comments already masked), or len(code)."""
    depth = 0
    for i in range(k, len(code)):
        c = code[i]
        if c in "[({":
            depth += 1
        elif c in "])}":
            depth -= 1
            if depth == 0:
                return i
    return len(code)


def _rs_str(lit: str) -> str | None:
    """A Rust str literal's value (".." with escapes, r".." / r#".."#), or None (a byte / C string, an escape the scan
    does not know)."""
    if lit.startswith("r"):
        h = len(lit[1:]) - len(lit[1:].lstrip("#"))
        return lit[2 + h:len(lit) - 1 - h]
    if not (lit.startswith('"') and lit.endswith('"')):
        return None
    s, out, i = lit[1:-1], [], 0
    while i < len(s):
        c = s[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        e = s[i + 1:i + 2]
        if e in RS_ESC:
            out.append(RS_ESC[e])
            i += 2
        elif e == "x" and re.fullmatch(r"[0-7][0-9a-fA-F]", s[i + 2:i + 4]):
            out.append(chr(int(s[i + 2:i + 4], 16)))
            i += 4
        elif e == "u" and (m := re.match(r"\{([0-9a-fA-F_]{1,8})\}", s[i + 2:])):
            try:
                out.append(chr(int(m.group(1).replace("_", ""), 16)))
            except ValueError:
                return None
            i += 2 + len(m.group(0))
        elif e in ("\n", "\r"):
            i += 1
            while i < len(s) and s[i] in " \t\r\n":
                i += 1
        else:
            return None
    return "".join(out)


def _rs_target(root: Path, rel: str, lit: str, kind: str) -> str | None:
    """Why `lit` (a #[path] / include! / Cargo path, relative to the file `rel`) is not an existing library .rs file
    the scan reads, or None. A #[path] in a file other than lib.rs / main.rs / mod.rs may also resolve under the
    file's stem dir (an inline module's path); deeper inline nesting is not followed (no such file: fails closed)."""
    if not lit.endswith(".rs"):
        return "not a .rs file"
    if lit.startswith("/") or "\\" in lit or re.match(r"[A-Za-z]:", lit) or "\0" in lit:
        return "an absolute path"
    here = Path(rel).parent
    cands = [here / lit]
    if kind == "path" and Path(rel).name not in ("lib.rs", "main.rs", "mod.rs"):
        cands.append(here / Path(rel).stem / lit)
    for c in cands:
        n = os.path.normpath(str(c))
        if n == ".." or n.startswith("../") or n == ".":
            return "leaves the library"
        if SKIP_DIRS & set(Path(n).parts):
            return "in a dir the scan skips"
        if rust_test_only(n) and not rust_test_only(rel) and kind not in ("cargo:test", "cargo:bench", "cargo:example"):
            return "a test-only file (tests/, benches/: the own-package rule does not read it as module code)"
    for c in cands:
        p = root / os.path.normpath(str(c))
        if p.is_file() and not p.is_symlink() and not any(x.is_symlink() for x in p.parents if root in x.parents):
            return None
    return "no such .rs file in the library (fails closed)"


def cargo_path_hits(root: Path, rel: str, raw: bytes, lines: list[str]) -> list[Hit]:
    """rs_path_hits for Cargo.toml, rust-toolchain(.toml) and .cargo/config(.toml)."""
    import tomllib  # noqa: PLC0415
    name = Path(rel).name

    def at(val: str) -> str:
        k = next((i for i, x in enumerate(lines, 1) if val and val in x), 1)
        return f"{rel}:{k}"
    if Path(rel).parent.name == ".cargo":
        return [Hit("b", RSPATH, f"{rel}:1", "a cargo config (build tools, wrappers, linker: fails closed)")]
    if name == "rust-toolchain" and re.fullmatch(rb"\s*[A-Za-z0-9._-]+\s*", raw):
        return []   # the legacy form: a channel name only
    try:
        d = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        return [Hit("b", RSPATH, f"{rel}:1", f"{name} does not parse (fails closed): {type(e).__name__}")]
    if name != "Cargo.toml":
        t = d.get("toolchain")
        if isinstance(t, dict) and "path" in t:
            return [Hit("b", RSPATH, at("path"), "a custom toolchain path (fails closed)")]
        return []
    out: list[Hit] = []
    here = Path(rel).parent
    for key in CARGO_TARGETS:
        ts = d.get(key)
        for t in ([ts] if isinstance(ts, dict) else ts if isinstance(ts, list) else []):
            p = t.get("path") if isinstance(t, dict) else None
            if p is not None:
                why = _rs_target(root, rel, p, f"cargo:{key}") if isinstance(p, str) else "not a string"
                if why:
                    out.append(Hit("b", RSPATH, at(p if isinstance(p, str) else "path"), f"[{key}] path: {why}"))
    b = (d.get("package") or {}).get("build") if isinstance(d.get("package"), dict) else None
    if isinstance(b, str):
        why = _rs_target(root, rel, b, "cargo")
        if why:
            out.append(Hit("b", RSPATH, at(b), f"build script: {why}"))
    elif b is not None and not isinstance(b, bool):
        out.append(Hit("b", RSPATH, at("build"), "build script: not a string (fails closed)"))

    def deps(x, top: bool) -> None:   # every other `path` (dependencies, patch, workspace, metadata): a dir inside
        if isinstance(x, dict):
            for k, v in x.items():
                if top and k in CARGO_TARGETS:
                    continue
                if k == "path" and isinstance(v, str):
                    n = os.path.normpath(str(here / v))
                    if v.startswith("/") or n == ".." or n.startswith("../"):
                        out.append(Hit("b", RSPATH, at(v), "dependency path: leaves the library"))
                    elif SKIP_DIRS & set(Path(n).parts):
                        out.append(Hit("b", RSPATH, at(v), "dependency path: in a dir the scan skips"))
                else:
                    deps(v, False)
        elif isinstance(x, list):
            for v in x:
                deps(v, False)
    deps(d, True)
    return out


# ------------------------------------------------------------------------------------------------ the scan
def _walk_error(e: OSError):
    raise e   # a folder the scan cannot list (permissions, a race): the scan stops, the night is refused (fails closed)


def files(root: Path):
    for dp, dn, fn in os.walk(root, onerror=_walk_error):
        dn[:] = sorted(d for d in dn if d not in SKIP_DIRS)
        for f in sorted(fn):
            p = Path(dp) / f
            if p.is_file() and not p.is_symlink():
                yield p


def is_test(rel: str) -> bool:
    return "/tests/" in f"/{rel}" or rel.endswith("_test.py") or Path(rel).name.startswith("test_") or "/benches/" in rel


def mask(line: str, values: list[str]) -> str:
    for v in values:
        line = line.replace(v, "<masked>")
    return line


def literal_hits(ex: Exam, rel: str, i: int, line: str, numbers: bool) -> list[Hit]:
    out: list[Hit] = []
    where = f"{rel}:{i}"
    sealed: list[str] = []
    found: list[tuple[str, str, str]] = []   # cat, kind, value
    for m in TID.finditer(line):
        t = m.group(1)
        if t in ex.known:
            found.append(("info", f"known id {t}", t))
        elif t in ex.dev:
            found.append(("a", f"first-time dev id {t}", t))
        else:
            why = "a task package exists" if t in ex.packaged else "no task package found: a placeholder?"
            found.append(("a", f"an id not known at lineage {ex.n} ({why})", t))
            sealed.append(t)
    for m in TOKEN_SHAPE.finditer(line):
        found.append(("a", "a held-out token", m.group(1)))
        sealed.append(m.group(1))
    for t in ex.tokens:
        if t in line and not TOKEN_SHAPE.search(t):
            found.append(("a", "a held-out token", t))
            sealed.append(t)
    if numbers:
        for m in SIX.finditer(line):
            s = int(m.group(1))
            if HELDOUT_BLOCK[0] <= s <= HELDOUT_BLOCK[1]:
                found.append(("a", "a number in the held-out seed block", m.group(1)))
                sealed.append(m.group(1))
            elif s in ex.dev_seeds:
                found.append(("a", "a first-time dev cell's seed", m.group(1)))
            elif s in ex.known_seeds:
                found.append(("c", "a known task's eval seed (judge)", m.group(1)))
    text = mask(line.strip(), sealed)[:180]
    for cat, kind, _v in found:
        out.append(Hit(cat, kind, where, text))
    return out


def code_hits(rel: str, i: int, line: str, prev: str, view: str, test: bool) -> list[Hit]:
    out: list[Hit] = []
    where = f"{rel}:{i}"
    s = line.strip()
    if s.startswith(("#", "//", "///", "//!")):
        return out
    for kind, rx in READS.items():
        if not re.search(rx, line):
            continue
        if kind in ("fs read",) and OWN_DIR.search(line + "\n" + prev):
            continue
        if kind == "routine package fields" and re.search(r"\bself\.seed\b", line):
            continue
        out.append(Hit("b", kind, where, s[:180]))
    for m in ENV_MACRO.finditer(line):
        if not (m.group(1).startswith("CARGO_") or m.group(1) == "OUT_DIR"):
            out.append(Hit("b", "environment (build-time)", where, s[:180]))
    for m in PY_IMPORT_RS.finditer(line):
        if m.group(1) not in PY_IMPORT_OK:
            out.append(Hit("b", f"pyo3 import of {m.group(1)}", where, s[:180]))
    out = [h for h in out if not (h.kind == "dynamic import" and PY_IMPORT_RS.search(line)
                                  and all(x in PY_IMPORT_OK for x in PY_IMPORT_RS.findall(line)))]
    for m in SUP_ATTR.finditer(line):
        a = next(g for g in m.groups() if g)
        if a not in VIEW_ATTRS and a not in ("bind", "py", "clone_ref", "getattr", "setattr", "hasattr", "call_method",
                                             "call_method0", "call_method1"):
            out.append(Hit("b", f"supervisor attribute {a} (outside the narrow view)", where, s[:180]))
        elif a == "task":
            out.append(Hit("b" if view == "wide" else "info",
                           "the task id (sup.task)" if view == "wide" else "the kind token (sup.task)", where, s[:180]))
    if not test:
        for kind, rx in KEYED.items():
            for m in re.finditer(rx, line):
                v = next((g for g in m.groups() if g), "")
                if v in KINDS or v in ("", "None"):
                    continue
                if kind == "task compare" and not re.fullmatch(r"T\d{3,4}|P\d[a-z]?|[A-Z]\d{3}.*", v):
                    continue
                out.append(Hit("c", kind, where, s[:180]))
    return out


def _include_ok(root: Path, rel: str, arg: str) -> bool:
    """include_str! / include_bytes! of a literal path that resolves to a file inside the library package."""
    if not (arg.startswith('"') and arg.endswith('"')) or len(arg) < 3:
        return False
    lit = arg[1:-1]
    if lit.startswith("/") or "\\" in lit:
        return False
    p = Path(os.path.normpath(root / Path(rel).parent / lit))
    try:
        inside = p.relative_to(root)
    except ValueError:
        return False
    if SKIP_DIRS & set(inside.parts):   # a folder files() never reads (.pytest_cache, __pycache__, ...): never scanned
        return False
    return p.is_file() and not p.is_symlink()


def rust_test_only(rel: str) -> bool:
    """A Rust integration test or bench (rust/<crate>/tests/, benches/): its own crate, built only by `cargo test` in
    the night's code gate (the night box), never linked into the module a lane box loads."""
    return rel.startswith("rust/") and rel.endswith(".rs") and ("/tests/" in rel or "/benches/" in rel)


UP_CHAIN = re.compile(r"(?<![.\w])(__file__|HERE)\b[^\n]*")


def ups_beyond(rel: str, line: str, here_ups: int) -> bool:
    """Does a path built from the bare __file__ (or HERE, `here_ups` levels above this file) climb above the library
    package's root? Every `.parent` / `dirname(` after it is one level, `.parents[N]` is N + 1; the root is
    len(rel's parts) levels above the file."""
    for m in UP_CHAIN.finditer(line):
        tail = m.group(0)
        n = (0 if m.group(1) == "__file__" else here_ups) + len(re.findall(r"\.parent\b(?!s)", tail))
        n += sum(int(k) + 1 for k in re.findall(r"\.parents\[\s*(\d+)\s*\]", tail))
        n += len(re.findall(r"\bdirname\(", line))
        if re.search(r"\.parents\[\s*[^\d\s]", tail) or n > len(Path(rel).parts):
            return True
    return False


def lane_inert(root: Path) -> set[str]:
    """Files under rust/ that never reach a lane box: stage/box.py install_library ships a Rust library without rust/
    (only the compiled module), so a non-Rust file there is inert unless a Rust source include_str!s it into the
    module (rust/jl-py/src/helpers.py is). Rust integration tests and benches: rust_test_only."""
    rd = root / "rust"
    if not rd.is_dir() or not (root / "library" / "build.json").is_file():
        return set()
    inc: set[str] = set()
    out: set[str] = set()
    for p in files(rd):
        rel = str(p.relative_to(root))
        if p.suffix == ".rs":
            for m in INCLUDE.finditer(p.read_text(errors="replace")):
                a = m.group(1).strip()
                if a.startswith('"') and a.endswith('"'):
                    inc.add(os.path.normpath(str(Path(rel).parent / a[1:-1])))
                else:
                    return set()   # an include we cannot resolve: nothing under rust/ is taken as inert
        elif p.suffix != ".rs" and p.name != "build.rs":
            out.add(rel)
    return out - inc


def anchored(line: str, names: set[str]) -> bool:
    return bool(OWN_ANCHOR.search(line)) or any(re.search(rf"(?<![.\w]){re.escape(n)}\b", line) for n in names)


def own_hits(root: Path, rel: str, i: int, line: str, recent: list[str], names: set[str] | None = None) -> list[Hit]:
    """(b) own package (D132 condition 1) on one code line; `recent` = the 3 lines before it (from_code of an included
    library file only); `names` = the names assigned from an anchor so far in this function (updated here)."""
    out: list[Hit] = []
    where = f"{rel}:{i}"
    s = line.strip()
    names = set() if names is None else names
    if FUNC_START.match(line):
        names.clear()
    if s.startswith(("#", "//", "///", "//!")) or rust_test_only(rel):
        return out
    d = NAME_DEF.match(line)
    rcn = {n[4:] for n in names if n.startswith("\0rc:")}
    from_rc = bool(RC_SRC.search(line)) or any(re.search(rf"(?<![.\w]){re.escape(n)}\b", line) for n in rcn)
    if CHECK_FIELD_READ.search(line) and (from_rc or line.rstrip().endswith(".rs") or rel.endswith(".rs")):
        out.append(Hit("b" if REGION_EXTENT["mode"] == "flag" else "note", CHECK_FIELD_KIND, where, s[:180]))
    if d:
        (names.add if RC_SRC.search(d.group(2)) or (from_rc and not CHECK_FIELD_READ.search(d.group(2)))
         else names.discard)(f"\0rc:{d.group(1)}")
    if d and d.group(1) not in ("HERE", "MODELS", "models_dir"):
        if anchored(d.group(2), names) and not re.search(OWN_READ, d.group(2)):   # a path, not what was read
            names.add(d.group(1))
        else:
            names.discard(d.group(1))
    body = line
    for m in INCLUDE.finditer(line):   # include_*!: a file outside the library (build time) is a hit; inside, it is scanned
        if not _include_ok(root, rel, m.group(1).strip()):
            out.append(Hit("b", "own package: include of a file outside the library", where, s[:180]))
        body = body.replace(m.group(0), "include_(")
    if re.search(OWN_READ, body) and not anchored(body, names):
        out.append(Hit("b", "own package: file read", where, s[:180]))
    for kind, rx in OWN.items():
        if not re.search(rx, body):
            continue
        if kind == RUNCODE_OWN_KIND and re.search(r"\bPyModule::from_code", body) and \
                not re.search(r"(?<![.\w])(?:exec|eval|compile)\(|\bpy\.(?:eval|run)\b|\bPython::(?:eval|run)\b", body):
            inc = [m.group(1) for x in recent + [line] for m in FROM_INCLUDED.finditer(x)]
            if inc and all(_include_ok(root, rel, f'"{f}"') and f.endswith(".py") for f in inc):
                continue   # the module's code is the library's own .py file, included at build time and scanned itself
        out.append(Hit("b", kind, where, s[:180]))
    m = ANCHOR_DEF.match(line)
    if m and not OWN_ANCHOR.search(m.group(2)):
        out.append(Hit("b", "own package: own-dir name assigned from elsewhere", where, s[:180]))
    if rel.endswith(".py") and ups_beyond(rel, body, int(names_ups(names))):
        out.append(Hit("b", "own package: path leaves the library", where, s[:180]))
    if m and m.group(1) == "HERE":   # how far HERE is above this file, for the lines after it
        names.discard("\0here=1")
        k = len(re.findall(r"\.parent\b(?!s)", m.group(2))) + sum(int(x) + 1 for x in re.findall(r"\.parents\[\s*(\d+)", m.group(2)))
        names.add(f"\0here={k}")
    return out


def names_ups(names: set[str]) -> int:
    return next((int(n.split("=")[1]) for n in names if n.startswith("\0here=")), 1)


def own_data_hits(rel: str, i: int, line: str) -> list[Hit]:
    """(b) own package in a data or text file (a model file, a table, a note): a cell path or an absolute path."""
    if OWN_DATA.search(line):
        return [Hit("b", "own package: path in a data file", f"{rel}:{i}", line.strip()[:180])]
    return []


ELF = b"\x7fELF"
PICKLED = {".pkl", ".pickle", ".pt", ".pth", ".joblib", ".ckpt"}


def rust_sources_sha(rust_dir: Path) -> str:
    """night/jlbuild.py sources_sha (the identity a gate build is bound to), recomputed without importing the night."""
    h = hashlib.sha256()
    for dp, dn, fn in os.walk(rust_dir, onerror=_walk_error):
        relp = Path(dp).relative_to(rust_dir)
        dn[:] = sorted(d for d in dn if not (d == "target" and relp == Path(".")) and d not in (".git", "__pycache__"))
        for n in sorted(fn):
            p = Path(dp) / n
            if p.is_file() and not p.is_symlink():
                h.update(p.relative_to(rust_dir).as_posix().encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def own_binding(root: Path) -> list[Hit]:
    """(b) own package: a compiled module is only read through its source. library/build.json (the gate's record) must
    name it with its sha256 and bytes, and its sources_sha256 must be the rust/ next to it, recomputed here. Any other
    compiled file (ELF, .so/.dylib/.a/.rlib/.o) or a pickled file (code runs when it loads) is a hit."""
    out: list[Hit] = []
    man_p = root / "library" / "build.json"
    art = None
    if man_p.is_file():
        try:
            m = json.loads(man_p.read_text())
        except ValueError:
            m = None
        if not isinstance(m, dict) or not m.get("artifact"):
            out.append(Hit("b", "own package: compiled module record unreadable", "library/build.json:1", ""))
        else:
            art = str(m["artifact"])
            ap = root / art
            if not ap.is_file():
                out.append(Hit("info", "compiled module not in this copy (its record only)", "library/build.json:1", art))
            else:
                if ap.stat().st_size != m.get("bytes") or hashlib.sha256(ap.read_bytes()).hexdigest() != m.get("sha256"):
                    out.append(Hit("b", "own package: compiled module does not match its record", f"{art}:1", ""))
                if not (root / "rust").is_dir():
                    out.append(Hit("b", "own package: compiled module without its source", f"{art}:1", ""))
                elif rust_sources_sha(root / "rust") != m.get("sources_sha256"):
                    out.append(Hit("b", "own package: compiled module not built from the source here", f"{art}:1", ""))
                else:
                    out.append(Hit("info", "compiled module bound to the source here", f"{art}:1",
                                   str(m.get("sources_sha256"))[:16]))
    for p in files(root):
        rel = str(p.relative_to(root))
        if rel == art:
            continue
        if p.suffix in PICKLED:
            out.append(Hit("b", "own package: pickled file (code runs when it loads)", f"{rel}:1", ""))
            continue
        if p.suffix in {".so", ".dylib", ".a", ".rlib", ".o", ".pyd"}:
            out.append(Hit("b", "own package: compiled file no record binds to a source", f"{rel}:1", ""))
            continue
        try:
            with open(p, "rb") as f:
                head = f.read(4)
        except OSError:
            continue
        if head == ELF:
            out.append(Hit("b", "own package: compiled file no record binds to a source", f"{rel}:1", ""))
    return out


def binary_ids(p: Path, ex: Exam, rel: str) -> list[Hit]:
    """Compiled and model files: ids and tokens only (never numbers: random bytes read as digits)."""
    if p.stat().st_size > MAX_BYTES:
        return [Hit("info", "skipped (too large)", rel, str(p.stat().st_size))]
    if p.suffix == ".safetensors":
        try:
            with open(p, "rb") as f:
                n = int.from_bytes(f.read(8), "little")
                text = f.read(min(n, 50_000_000)).decode(errors="replace")
        except OSError:
            return []
        lines = [text]
    else:
        r = subprocess.run(["timeout", "300", "strings", "-n", "6", str(p)], capture_output=True, text=True,
                           errors="replace")
        lines = r.stdout.splitlines()
    out = []
    for i, ln in enumerate(lines, 1):
        for h in literal_hits(ex, rel, i, ln, numbers=False):
            h.where = f"{rel}:strings#{i}"
            h.text = f"(compiled) {h.text[:120]}"
            out.append(h)
    return out


TEXT_CAP = 50_000_000   # a text file over it is not read (data: an info line, as before)
BIGCODE = "code file over the size cap"   # (b), never allow-listed (overseer's ruling Nov 26 ~20:35Z)


def big_code(rel: str) -> bool:
    """A file the scan reads as code (CODE_EXT: .py .rs .sh .pyi .cu and no suffix; build.rs) or as build config by
    rs_path_hits (Cargo.toml, rust-toolchain(.toml), .cargo/config(.toml)): over TEXT_CAP it is a (b) hit, never
    skipped, since none of the code rules would read it."""
    q = Path(rel)
    return q.suffix in CODE_EXT or q.name in ("build.rs", "Cargo.toml", "rust-toolchain", "rust-toolchain.toml") or (
        q.parent.name == ".cargo" and q.name in ("config", "config.toml"))


def scan(root: Path, ex: Exam, allow: list[dict], view: str, base: Path | None = None) -> dict:
    hits: list[Hit] = loader_hits(root, allow, base)
    inert: set[str] = set()
    if OWN_ON["on"]:
        hits += own_binding(root)
        inert = lane_inert(root)
        if inert:
            hits.append(Hit("info", "not on a lane box (under rust/, not compiled in): own-package rule not applied", "rust/",
                            ", ".join(sorted(inert))[:400]))
    nfiles = 0
    for p in files(root):
        rel = str(p.relative_to(root))
        nfiles += 1
        if p.suffix in BIN_EXT or p.suffix == ".safetensors":
            hits += binary_ids(p, ex, rel)
            continue
        if p.stat().st_size > TEXT_CAP:
            if big_code(rel):   # (b): never through the allow lists, every view
                hits.append(Hit("b", BIGCODE, f"{rel}:1", f"{p.stat().st_size} bytes, over the scan's {TEXT_CAP}-byte "
                                "cap: never read (fails closed)"))
            else:
                hits.append(Hit("info", "skipped (too large)", rel, ""))
            continue
        raw = p.read_bytes()
        fbytes = raw
        if b"\x00" in raw[:8192] and p.suffix not in TEXT_EXT:
            hits += binary_ids(p, ex, rel)
            continue
        text = raw.decode("utf-8", errors="replace")
        code = p.suffix in CODE_EXT or p.name == "build.rs"
        test = is_test(rel)
        sha = hashlib.sha256(raw).hexdigest()
        prev = ""
        fh: list[Hit] = []
        lines = text.splitlines()
        names: set[str] = set()
        for i, line in enumerate(lines, 1):
            fh += literal_hits(ex, rel, i, line, numbers=True)
            if code:
                fh += code_hits(rel, i, line, prev, view, test)
            if OWN_ON["on"] and rel not in inert:
                fh += own_hits(root, rel, i, line, lines[max(0, i - 4):i - 1], names) if code else \
                    own_data_hits(rel, i, line)
            prev = (prev + "\n" + line)[-600:]
        ctx = LineCtx(rel, fbytes, lines)
        for h in fh:
            if h.cat in ("a", "b", "c") and h.kind.startswith("own package:"):
                ln = h.where.rsplit(":", 1)[-1]
                raw = lines[int(ln) - 1] if ln.isdigit() and 0 < int(ln) <= len(lines) else None
                a, stale = allowed_own(allow, sha, h.kind, h.text, raw)
                if a:
                    h.allow, h.cat = a, "allowed"
                elif stale:
                    h.kind = f"{h.kind} [allow-list entry {stale}]"
                continue
            if h.cat in ("a", "b", "c"):
                a, stale = allowed(allow, sha, h.kind, h.text, ctx, h.where)
                if a:
                    h.allow, h.cat = a, "allowed"
                elif stale:
                    h.kind = f"{h.kind} [allow-list entry {stale}]"
        hits += fh
        hits += nonascii_hits(ex, rel, fbytes, text, lines)   # after the allow lists: never cleared by an entry
        hits += rs_path_hits(ex, root, rel, fbytes, text, lines)   # (b) Rust paths: the same
    hits += link_hits(ex, root)   # (b) links: after the allow lists, never cleared, every view
    hits += skipdir_hits(ex, root)   # (b) skipped-name folders: the same
    hits += pyc_hits(ex, root)    # (b) compiled Python without its source: the same
    hits += pickle_hits(ex, root)   # (b) pickles, loose or in an archive: the same
    return {"files": nfiles, "hits": hits}


# ------------------------------------------------------------------------------------------------ the loader
LOADER = re.compile(r"library/r(\d+)\.py")


def loaders(root: Path) -> dict[int, Path]:
    return {int(m.group(1)): p for p in sorted((root / "library").glob("r*.py"))
            if (m := LOADER.fullmatch(str(p.relative_to(root))))}


def _changed(a: Path, b: Path, allow: list[dict]) -> tuple[int, int]:
    """(lines that differ, of which outside the allowlist) between loader files a (before) and b (after)."""
    import difflib  # noqa: PLC0415
    la, lb = a.read_text(errors="replace").splitlines(), b.read_text(errors="replace").splitlines()
    diff = [x for x in difflib.unified_diff(la, lb, lineterm="", n=0)
            if x[:1] in "+-" and not x.startswith(("+++", "---"))]
    outside = [x for x in diff if x[1:].strip() and not any(e.get("match") and e["_rx"].search(x[1:].strip())
                                                           for e in allow)]
    return len(diff), len(outside)


def loader_hits(root: Path, allow: list[dict], base: Path | None = None) -> list[Hit]:
    """A night ships its loader as library/r<N+1>.py, byte-identical to r<N>.py unless it changed the loader. Every
    loader that is not byte-identical to the one before it (the package's r<N-1>.py; with a base package, also the
    same file there and the base's newest loader for a new one) is listed as "loader changed" (judged, c)."""
    out: list[Hit] = []
    mine = loaders(root)
    ks = sorted(mine)
    pairs = [(mine[a], mine[b], f"r{b}.py vs r{a}.py") for a, b in zip(ks, ks[1:])]
    if base is not None and (theirs := loaders(base)):
        newest = theirs[max(theirs)]
        for k, p in mine.items():
            ref = theirs.get(k) or (newest if k > max(theirs) else None)
            if ref is not None:
                pairs.append((ref, p, f"r{k}.py vs the input library's {ref.name}"))
    for a, b, what in pairs:
        if a.read_bytes() == b.read_bytes():
            continue
        n, m = _changed(a, b, allow)
        out.append(Hit("c", f"loader changed: {what}: {n} lines differ, {m} match no allow-list line",
                       f"library/{b.name}:1", "(diff)"))
    return out


# ------------------------------------------------------------------------------------------------ report
def verdict(hits: list[Hit]) -> tuple[int, str]:
    cats = {h.cat for h in hits}
    if cats & {"a", "b"}:
        return 3, "HIT (a/b): first-time scores of this library are void for the generation (D108 rule 1)"
    if "c" in cats:
        return 4, "JUDGE (c): behaviour keyed on a task id or a known eval seed, to be judged"
    return 0, "clean"


def own_extra(hits: list[Hit]) -> dict:
    """The JSON's own-package keys (only with the rule on): the verdict on the old rules alone, the own-package hits,
    and how the compiled module is bound."""
    old = [h for h in hits if not h.kind.startswith("own package:")]
    own = [h for h in hits if h.kind.startswith("own package:") and h.cat in ("a", "b", "c")]
    bind = [h.kind for h in hits if h.cat == "info" and h.kind.startswith("compiled module")]
    return {"exit_old": verdict(old)[0], "own_package": {"hits": len(own),
                                                        "first": [f"{h.kind} at {h.where}" for h in own[:20]],
                                                        "compiled": bind or None},
            "notes": extent_notes(hits)}


def extent_notes(hits: list[Hit]) -> list[str]:
    """The region-extent reads (overseer, Nov 25 17:35Z): one NOTE line, never counted, never in the exit code."""
    by: dict[str, list[str]] = defaultdict(list)
    for h in hits:
        if h.cat == "note" and h.kind == CHECK_FIELD_KIND:
            f, ln = h.where.rsplit(":", 1)
            by[f].append(ln)
    return [REGION_EXTENT_NOTE.format(where=", ".join(f"{f}:{', :'.join(ls)}" for f, ls in by.items()))] if by else []


def table(src: str, ex: Exam, view: str, res: dict, show_allowed: bool) -> str:
    hits = res["hits"]
    code, why = verdict(hits)
    groups: dict[tuple[str, str], list[Hit]] = defaultdict(list)
    for h in hits:
        if h.cat in ("info", "note") or (h.cat == "allowed" and not show_allowed):
            continue
        groups[(h.cat, h.kind)].append(h)
    lines = [f"libscan {src}  lineage {ex.n}  view {view}  files {res['files']}  -> exit {code}: {why}",
             f"{'cat':7} {'n':>4}  {'what':96} first at"]
    order = {"a": 0, "b": 1, "c": 2, "allowed": 3}
    for (cat, kind), hs in sorted(groups.items(), key=lambda kv: (order.get(kv[0][0], 9), kv[0][1])):
        extra = f" [{hs[0].allow}]" if cat == "allowed" else ""
        lines.append(f"{cat:7} {len(hs):>4}  {kind[:96]:96} {hs[0].where}{extra}")
    na = sum(1 for h in hits if h.cat == "allowed")
    known = sorted({h.kind.split()[-1] for h in hits if h.cat == "info" and h.kind.startswith("known id")})
    lines.append(f"allowlisted lines: {na}; known ids present: {', '.join(known) or 'none'}")
    lines += [f"NOTE {x}" for x in extent_notes(hits)]
    return "\n".join(lines)


def from_git(sha: str, libgit: Path) -> Path:
    base = Path(os.environ.get("LIBSCAN_TMP", "/data/jane-hegemon/scratch"))
    base.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="libscan-", dir=str(base)))
    a = subprocess.run(["timeout", "120", "git", f"--git-dir={libgit}", "archive", sha], capture_output=True)
    if a.returncode:
        shutil.rmtree(tmp, ignore_errors=True)
        raise SystemExit(f"libscan: git archive {sha}: {a.stderr.decode()[-200:]}")
    subprocess.run(["timeout", "120", "tar", "-x", "-C", str(tmp)], input=a.stdout, check=True)
    return tmp


def run_libraries(run: Path) -> list[tuple[str, Path, Path | None]]:
    """A lineage run's libraries, read-only: the seed library, then every night library that shipped
    (rounds/*/night/night.json `shipped` -> `library_out`, its input `library_in` as the loader base), in round
    order."""
    out: list[tuple[str, Path, Path | None]] = []
    if (run / "seed-library").is_dir():
        out.append(("seed", run / "seed-library", None))
    for nj in sorted(run.glob("rounds/*/night/night.json")):
        try:
            d = json.loads(nj.read_text())
        except (OSError, ValueError):
            continue
        if d.get("shipped") and d.get("library_out") and Path(d["library_out"]).is_dir():
            base = Path(str(d.get("library_in") or ""))
            out.append((f"{nj.parent.parent.name} ({d.get('library_sha_out') or '?'})", Path(d["library_out"]),
                        base if d.get("library_in") and base.is_dir() else None))
    return out


def names_cli(paths: list[str]) -> int:
    """--names FILE...: each file's py_names (the line-bound entry's `names_sha256`), or `none` (no line route)."""
    if not paths:
        print("libscan: --names FILE [FILE ...]", file=sys.stderr)
        return 2
    rc = 0
    for p in paths:
        try:
            n = py_names(Path(p).read_bytes())
        except OSError as e:
            print(f"libscan: {p}: {e.strerror}", file=sys.stderr)
            rc = 2
            continue
        print(f"{n or 'none'}  {p}")
    return rc


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--names"]:
        return names_cli(argv[1:])
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--library", help="library package dir, or git:<sha> (with --libgit)")
    ap.add_argument("--run", help="a lineage run dir: scan its seed library and every shipped night library")
    ap.add_argument("--exam", required=True)
    ap.add_argument("--lineage", type=int)
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--view", choices=("wide", "narrow"), help="default: the exam's library_view (absent = wide)")
    ap.add_argument("--allow", action="append",
                    help="allow-list file(s), repeatable; default scripts/libscan-allow.json + libscan-allow-own.json")
    ap.add_argument("--libgit", default="/data/jane-hegemon/library.git")
    ap.add_argument("--base", help="the library this one was made from (a night's input): loaders compared with it")
    ap.add_argument("--show-allowed", action="store_true")
    ap.add_argument("--no-own-package", action="store_true",
                    help="the rules before D132 condition 1 only (no own-package rule): the old scan exactly, but for "
                         "the non-ASCII identifier, symlink, compiled-Python, Rust-path, skipped-folder, big-code-file "
                         "and pickle rules, which stay on")
    ap.add_argument("--region-extent", choices=("note", "flag"),
                    help="a region-extent read (place.half): a NOTE (default; the overseer's ruling, Nov 25) or a (b) "
                         "hit; default: the exam's libscan_region_extent, absent = note")
    a = ap.parse_args(argv)
    OWN_ON["on"] = not a.no_own_package
    allow_files = [Path(x) for x in (a.allow or [str(ALLOW), str(ALLOW_OWN)]) if x]
    exam_path = Path(a.exam)
    if not exam_path.is_file():
        print(f"libscan: no exam {exam_path}", file=sys.stderr)
        return 2
    exam_d = json.loads(exam_path.read_text())
    view = a.view or ("narrow" if exam_d.get("library_view") == "narrow" else "wide")
    REGION_EXTENT["mode"] = a.region_extent or ("flag" if exam_d.get("libscan_region_extent") == "flag" else "note")
    ex = load_exam(exam_path, a.lineage)
    if a.run:
        libs = run_libraries(Path(a.run))
        if not libs:
            print(f"libscan: no library in {a.run}", file=sys.stderr)
            return 2
        allow = [e for f in allow_files for e in load_allow(f, view)]
        worst, rows = 0, []
        for label, lib, base in libs:
            res = scan(lib, ex, allow, view, base)
            code, _why = verdict(res["hits"])
            worst = 3 if 3 in (worst, code) else max(worst, code)
            print(table(f"{label} {lib}", ex, view, res, a.show_allowed))
            rows.append({"label": label, "library": str(lib), "exit": code, "files": res["files"],
                         "hits": [h.__dict__ for h in res["hits"] if h.cat not in ("info", "note")],
                         **(own_extra(res["hits"]) if OWN_ON["on"] else {})})
        if a.json_out:
            Path(a.json_out).write_text(json.dumps({"run": a.run, "exam": str(exam_path), "lineage": ex.n,
                                                    "view": view, "exit": worst, "libraries": rows}, indent=1))
        return worst
    if not a.library:
        print("libscan: --library or --run", file=sys.stderr)
        return 2
    tmp = None
    root = Path(a.library)
    if a.library.startswith("git:"):
        tmp = root = from_git(a.library[4:], Path(a.libgit))
    elif not root.is_dir():
        print(f"libscan: no library dir {root}", file=sys.stderr)
        return 2
    try:
        res = scan(root, ex, [e for f in allow_files for e in load_allow(f, view)], view,
                   Path(a.base) if a.base else None)
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)
    code, why = verdict(res["hits"])
    print(table(a.library, ex, view, res, a.show_allowed))
    if a.json_out:
        Path(a.json_out).write_text(json.dumps({
            "library": a.library, "exam": str(exam_path), "lineage": ex.n, "view": view, "exit": code, "verdict": why,
            "files": res["files"],
            "hits": [h.__dict__ for h in res["hits"] if h.cat not in ("info", "note")],
            "known_ids": sorted({h.kind.split()[-1] for h in res["hits"] if h.kind.startswith("known id")}),
            **(own_extra(res["hits"]) if OWN_ON["on"] else {})}, indent=1))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
