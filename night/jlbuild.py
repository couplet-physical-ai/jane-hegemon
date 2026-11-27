"""Jane's library in Rust (lineage 4+, exam `night.library`, D56): the toolchain, the code gate, the library layout.

Lineages 1-3 never import this module: everything here is reached only when the exam has `night.library` with
`lang: "rust"` (night/run.py night_rule). Without the key a night is byte-identical to before.

**The library dir** (one package per night, as for a Python library; `install_library` names it jhlib_<sha8>):

    library/__init__.py
    library/rK.py               the shim: make(sup) -> the Rust object (one line of Python; K = the version)
    library/<module>.abi3.so    the x86_64 abi3 extension, built ONLY by the code gate below (never by Jane)
    library/build.json          the manifest: artifact path, sha256, bytes, target, glibc, abi3, toolchain, the sources'
                                sha256, the gate's results (install_library and the ship rule check it)
    rust/                       the cargo workspace (Cargo.toml, Cargo.lock, crates); never a target/ dir
    models/                     checker weights (safetensors) and their json

**The toolchain** (`stage_runtime`): the exam's pinned Rust toolchain (rustc, cargo, clippy, the x86_64 std), zig +
cargo-zigbuild (the cross linker, glibc floor from the key), the workspace's dependencies as an offline vendored
registry (`cargo vendor` of the seed's Cargo.lock), and a warm build cache, staged once under /data/floor/rt/ and
bound read-only into the night: at /opt/rust in Jane's sandbox (she builds and runs clippy and the replay herself),
and in the code gate's sandbox. Cargo is offline: the crate set is what the vendored registry holds.

**The code gate** (`run_gate`), run by the night's rehearsal service before every rehearsal and recorded in the
library it ships, in this order (the first failure stops it; the rehearsal does not run and does not count):

  1. build: the x86_64 abi3 extension (`cargo zigbuild --release --target x86_64-unknown-linux-gnu.<glibc>`), then an
     ELF check: x86-64, `PyInit_<module>` exported, no libpython, no glibc symbol newer than the key's floor;
  2. clippy at maximum (the key's lint profile on the command line, `-D warnings`, the lab's clippy.toml; no `allow` of
     a whole lint group in the sources);
  3. the workspace's own tests (`cargo test --workspace --locked --offline --no-fail-fast`, built for this machine in
     the dev profile without debug info; running them is capped at the recipe's `tests_max_s`, default 120 s): the
     Rust counterpart of the Python night's `test_rK+1.py` ship condition;
  4. the decision replay (night/jlreplay.py) of the library built for this machine, on the night's own train shift
     logs (a copy taken before Jane started, which she cannot edit), one library per work order made with that
     order's task, as on the floor.

Builds run on the devbox: an incremental rebuild + clippy + replay takes ~5-11 s and peaks at ~0.12-0.36 GB (D56 has
the numbers; the tests add ~25-30 s and ~0.5 GB anon on jane-lib with a warm cache, measured Nov 19; the ruling's thresholds for moving them to an x86 box are ~3 min and the night's memory). The gate's sandbox
is the night's (bubblewrap, user jane, no network) and, under the lineage's memory slices, runs in the night's own slice
(night/sandbox.py night_slice) together with Jane's sandbox: a Rust night still holds one night's memory, never two. The import check of the x86_64 artifact runs on a box, in
stage/box.py install_library (sha256 + `import` in the box's python), before any rehearsal cell runs.

    python3 -m night.jlbuild stage --seed LIBDIR [--exam EXAM.json]      stage the runtime (toolchain, vendor, warm cache)
    python3 -m night.jlbuild gate --lib LIBDIR --logs SHIFTLOGS --out DIR  one gate run, outside a night (smoke/tests)
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RT_VERSION = "jlrt-2"          # bump when the staged layout changes (jlrt-2: the warm cache holds the test build)
LIB_RUST = "rust"              # the workspace inside a library dir
MANIFEST = "library/build.json"
MANIFEST_FORMAT = "jl-build-1"
S_RUST = "/opt/rust"           # the staged runtime inside a sandbox (read-only)
S_CACHE = "/cache"             # the build cache inside a sandbox (read-write, outside /work)
S_LOGS = "/logs"               # the gate's pristine copy of the night's shift logs (read-only)
HOST_ARCH = {"aarch64": "aarch64-unknown-linux-gnu", "x86_64": "x86_64-unknown-linux-gnu"}
RUSTUP_HOME = Path(os.environ.get("RUSTUP_HOME") or Path.home() / ".rustup")
# 2 parallel compiler jobs: a night's memory (Jane's session, her builds and the code gate share one slice of ~1.75 GB)
# holds a full rebuild of every crate at 2 jobs (~1.1-1.3 GB peak) but not at 4 (~1.4-1.65 GB); incremental rebuilds
# (the normal case, a warm cache) peak at ~0.12-0.36 GB either way. Measured on the devbox, D56.
BUILD_JOBS = 2
# The test stage (D56, Nov 19): running the tests is capped by the recipe's tests_max_s (default, bounds); building
# them by the key's build_max_min like every build.
TESTS_MAX_S = 120
TESTS_MAX_S_BOUNDS = (30, 600)
JLIB_CACHE = Path(os.environ.get("JL_NIGHT_CACHE") or "/data/jane-hegemon/jlib-cache/night")

# ------------------------------------------------------------------------------------------------ the exam key
KEY_DEFAULTS = {"lang": "rust", "toolchain": "1.99.0", "target": "x86_64-unknown-linux-gnu", "glibc": "2.28",
                "abi3": "py310", "py_crate": "jl-py", "clippy": "max-1", "replay_p95_ms": 50, "build_max_min": 10,
                "lab_crates": ["jl-py", "jl-gpu"]}


def check_key(k) -> dict:
    """The exam's `night.library`, normalised (defaults filled in), or ValueError. Every field is pinned before the
    lineage starts: the toolchain, the robot's target and glibc floor, the abi3 floor, the Python crate, the clippy
    profile (CLIPPY_PROFILES), the replay's p95 bound (<= the robot's 50 ms gate) and the per-step build cap."""
    if not isinstance(k, dict):
        raise ValueError(f"night.library: want an object, got {k!r}")
    bad = sorted(set(k) - set(KEY_DEFAULTS))
    out = {**KEY_DEFAULTS, **k}
    if out["lang"] != "rust":
        bad.append("lang")
    if not (isinstance(out["toolchain"], str) and re.fullmatch(r"1\.\d{2,3}\.\d{1,2}", out["toolchain"])):
        bad.append("toolchain")
    if out["target"] != "x86_64-unknown-linux-gnu":
        bad.append("target")
    if not (isinstance(out["glibc"], str) and re.fullmatch(r"2\.\d{2}", out["glibc"])):
        bad.append("glibc")
    if not (isinstance(out["abi3"], str) and re.fullmatch(r"py3\d{1,2}", out["abi3"])):
        bad.append("abi3")
    if not (isinstance(out["py_crate"], str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,40}", out["py_crate"])):
        bad.append("py_crate")
    if out["clippy"] not in CLIPPY_PROFILES:
        bad.append("clippy")
    lc = out["lab_crates"]
    if not (isinstance(lc, list) and len(lc) <= 8 and all(isinstance(x, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,40}", x)
                                                          for x in lc)):
        bad.append("lab_crates")
    for name, lo, hi in (("replay_p95_ms", 1, 50), ("build_max_min", 2, 30)):
        v = out[name]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            bad.append(name)
    if bad:
        raise ValueError(f"night.library: bad or unknown field(s) {', '.join(sorted(set(bad)))} in {k!r} (want lang "
                         f"rust, toolchain 1.N.M, target x86_64-unknown-linux-gnu, glibc 2.NN, abi3 py3N, py_crate, "
                         f"clippy one of {sorted(CLIPPY_PROFILES)}, replay_p95_ms 1-50, build_max_min 2-30, lab_crates a "
                         f"list of crate names)")
    out["lab_crates"] = sorted(set(out["lab_crates"]))
    out["replay_p95_ms"] = float(out["replay_p95_ms"])
    out["build_max_min"] = float(out["build_max_min"])
    return out


def key_of(rule: dict | None) -> dict | None:
    """The normalised key from a night rule (night/run.py night_rule), or None (Python library: lineages 1-4 today)."""
    return (rule or {}).get("library")


# ------------------------------------------------------------------------------------------------ clippy at maximum
# The jl brief's profile: all / pedantic / nursery / cargo denied, the restriction lints it names, -D warnings. Given
# on the command line, so the workspace's own [lints] table cannot weaken it; an in-source `allow` of a single lint
# must carry a reason (allow_attributes_without_reason), and an `allow` of a whole group fails the gate (source scan).
_MAX1_LINTS = [
    "warnings", "clippy::all", "clippy::pedantic", "clippy::nursery", "clippy::cargo",
    "clippy::unwrap_used", "clippy::expect_used", "clippy::panic", "clippy::indexing_slicing",
    "clippy::arithmetic_side_effects", "clippy::float_cmp", "clippy::as_conversions",
    "clippy::wildcard_enum_match_arm", "clippy::unreachable", "clippy::todo", "clippy::unimplemented", "clippy::exit",
    "clippy::dbg_macro", "clippy::print_stdout", "clippy::print_stderr", "clippy::string_slice", "clippy::get_unwrap",
    "clippy::unwrap_in_result", "clippy::panic_in_result_fn", "clippy::lossy_float_literal", "clippy::float_cmp_const",
    "clippy::mem_forget", "clippy::rc_mutex", "clippy::undocumented_unsafe_blocks",
    "clippy::multiple_unsafe_ops_per_block", "clippy::allow_attributes_without_reason",
    "missing_debug_implementations", "unused_must_use", "unreachable_pub", "unused_qualifications", "rust_2018_idioms",
]
CLIPPY_PROFILES = {
    "max-1": {
        "deny": _MAX1_LINTS,
        # a property of the dependency graph (candle / pyo3 pull two majors of a few crates), not of the code
        "allow": ["clippy::multiple_crate_versions",
                  # contradicts rustc's unreachable_pub (denied): items of private modules are pub(crate) (jl-scaffold)
                  "clippy::redundant_pub_crate"],
        "clippy_toml": ("# The lab's clippy settings (the code checks use this file, not the workspace's own).\n"
                        "too-many-arguments-threshold = 8\ncognitive-complexity-threshold = 30\n"
                        "allow-unwrap-in-tests = false\nallow-expect-in-tests = false\n"
                        "allow-indexing-slicing-in-tests = false\n"
                        # D56 (jl-seed, Nov 18, Hegemon's ruling): jl-core's three unit newtypes wrap an f64, so
                        # their operators are float operations, which never panic or wrap. By their public path only:
                        # clippy matches the type's printed path, so a bare name or jl_core::units::X matches nothing
                        # (measured on jane-lib f3fa660 with clippy 1.99), and a type of the same name elsewhere is
                        # never allowed. jane-lib's workspace clippy.toml must say the same (profile_drift).
                        "arithmetic-side-effects-allowed = [\"jl_core::Metres\", \"jl_core::Radians\", "
                        "\"jl_core::Seconds\"]\n"),
    },
}
GROUP_ALLOW = re.compile(r"#!?\[\s*(?:allow|expect)\s*\(([^\]]*)\)\s*\]", re.S)
GROUPS = {"warnings", "clippy::all", "clippy::pedantic", "clippy::nursery", "clippy::cargo", "clippy::restriction",
          "clippy::complexity", "clippy::correctness", "clippy::perf", "clippy::style", "clippy::suspicious",
          "unused", "nonstandard_style", "rust_2018_idioms", "future_incompatible"}


def clippy_args(profile: str) -> list[str]:
    p = CLIPPY_PROFILES[profile]
    return [a for lint in p["deny"] for a in ("-D", lint)] + [a for lint in p["allow"] for a in ("-A", lint)]


def group_allows(rust_dir: Path) -> list[str]:
    """`file:line: allow(clippy::pedantic)` for every attribute that switches off a whole lint group."""
    out = []
    for p in sorted(Path(rust_dir).rglob("*.rs")):
        if "target" in p.relative_to(rust_dir).parts:
            continue
        text = p.read_text(errors="replace")
        for m in GROUP_ALLOW.finditer(text):
            names = {re.sub(r"\s+", "", x) for x in m.group(1).split(",")}
            hit = sorted(n for n in names if n in GROUPS)
            if hit:
                line = text.count("\n", 0, m.start()) + 1
                out.append(f"{p.relative_to(rust_dir).as_posix()}:{line}: switches off {', '.join(hit)}")
    return out


def crate_dirs(rust_dir: Path) -> dict[str, list[str]]:
    """package name -> the workspace dirs (relative) whose Cargo.toml declares it (target/ skipped)."""
    out: dict[str, list[str]] = {}
    for p in sorted(Path(rust_dir).rglob("Cargo.toml")):
        rel = p.parent.relative_to(rust_dir)
        if "target" in rel.parts:
            continue
        m = re.search(r'(?ms)^\[package\][^\[]*?^name\s*=\s*"([^"]+)"', p.read_text(errors="replace"))
        if m:
            out.setdefault(m.group(1), []).append(rel.as_posix())
    return out


def _tree(d: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(x for x in Path(d).rglob("*") if x.is_file() and "target" not in x.relative_to(d).parts):
        h.update(p.relative_to(d).as_posix().encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def lab_crate_changes(rust_dir: Path, base_rust: Path, lab: list[str]) -> list[str]:
    """The lab's crates (key lab_crates: the robot interface, the GPU runtime) are read-only at night: each one the
    input library has must be at the same place with the same files, and no second crate may take its name."""
    now, then = crate_dirs(rust_dir), crate_dirs(base_rust)
    out = []
    for name in lab:
        if name not in then:
            continue
        if now.get(name) != then[name]:
            out.append(f"{name} moved or was duplicated ({', '.join(now.get(name) or ['removed'])})")
        elif any(_tree(Path(rust_dir) / d) != _tree(Path(base_rust) / d) for d in then[name]):
            out.append(f"{name} ({then[name][0]}/) was changed")
    return out


_COMMENT = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"', re.S)


def unsafe_outside(rust_dir: Path, lab: list[str]) -> list[str]:
    """`unsafe` code (blocks, fns, impls, traits) anywhere but in the lab's crates."""
    lab_dirs = [d for name in lab for d in crate_dirs(rust_dir).get(name, [])]
    out = []
    for p in sorted(Path(rust_dir).rglob("*.rs")):
        rel = p.relative_to(rust_dir).as_posix()
        if rel.startswith("target/") or any(rel.startswith(d + "/") for d in lab_dirs):
            continue
        text = _COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), p.read_text(errors="replace"))
        for m in re.finditer(r"\bunsafe\b", text):
            out.append(f"{rel}:{text.count(chr(10), 0, m.start()) + 1}")
    return out


def is_rust_skill(text: str) -> bool:
    """The crystallizer SKILL.md for a Rust library carries `library: rust` in its front matter (never shown to Jane:
    the night strips front matter from the system prompt)."""
    if not text.startswith("---\n"):
        return False
    end = text.find("\n---\n", 4)
    return end > 0 and re.search(r"(?m)^library:\s*rust\s*$", text[4:end]) is not None


# ------------------------------------------------------------------------------------------------ the library dir
def is_rust_library(d: Path) -> bool:
    d = Path(d)
    return (d / MANIFEST).is_file() or (d / LIB_RUST / "Cargo.toml").is_file()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def source_files(rust_dir: Path) -> list[Path]:
    """The workspace's files as they count for the artifact: everything under rust/ but build output and caches."""
    rust_dir = Path(rust_dir)
    out = []
    for dp, dn, fn in os.walk(rust_dir):
        rel = Path(dp).relative_to(rust_dir)
        dn[:] = sorted(d for d in dn if not (d == "target" and rel == Path(".")) and d not in (".git", "__pycache__"))
        out += [Path(dp) / n for n in sorted(fn) if (Path(dp) / n).is_file() and not (Path(dp) / n).is_symlink()]
    return out


def sources_sha(rust_dir: Path) -> str:
    """sha256 over the workspace's files (path + bytes), the identity the built artifact is bound to."""
    h = hashlib.sha256()
    for p in source_files(rust_dir):
        h.update(p.relative_to(rust_dir).as_posix().encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def read_manifest(lib: Path) -> dict | None:
    p = Path(lib) / MANIFEST
    if not p.is_file():
        return None
    try:
        m = json.loads(p.read_text())
    except ValueError as e:
        raise ValueError(f"{MANIFEST} is not valid JSON: {e}") from e
    return m if isinstance(m, dict) else None


def check_manifest(lib: Path, key: dict | None = None, require: tuple = ("build", "clippy", "replay")) -> dict:
    """A Rust library's artifact against its manifest: the file exists, its sha256 and size match, it is the only
    extension in library/, it was built from the workspace now in rust/ (sources sha256), every gate in `require`
    passed (the ship rule adds "test"; a library gated before the test stage existed, like the jl-seed seed, has no test
    record and still installs), and (with a key) for the key's target, glibc floor, abi3 floor, toolchain and clippy profile. -> the manifest, else ValueError."""
    lib = Path(lib)
    m = read_manifest(lib)
    if m is None:
        raise ValueError(f"no {MANIFEST}")
    if m.get("format") != MANIFEST_FORMAT:
        raise ValueError(f"{MANIFEST}: format {m.get('format')!r}, want {MANIFEST_FORMAT}")
    art = str(m.get("artifact") or "")
    if not re.fullmatch(r"library/[A-Za-z_][A-Za-z0-9_]*\.abi3\.so", art):
        raise ValueError(f"{MANIFEST}: artifact {art!r} is not library/<module>.abi3.so")
    p = lib / art
    if not p.is_file() or p.is_symlink():
        raise ValueError(f"{art} is missing")
    if p.stat().st_size != m.get("bytes") or sha256_file(p) != m.get("sha256"):
        raise ValueError(f"{art} does not match its sha256 in {MANIFEST}")
    others = sorted(x.name for x in (lib / "library").iterdir() if x.suffix == ".so" and x.name != p.name)
    if others:
        raise ValueError(f"library/ holds other built files: {', '.join(others)}")
    if not (lib / LIB_RUST / "Cargo.toml").is_file():
        raise ValueError(f"no {LIB_RUST}/Cargo.toml (the sources the artifact was built from)")
    if sources_sha(lib / LIB_RUST) != m.get("sources_sha256"):
        raise ValueError(f"{art} was not built from the sources in {LIB_RUST}/ (sources sha256 differs)")
    gates = m.get("gates") or {}
    failed = [g for g in require if not (gates.get(g) or {}).get("ok")]
    if failed:
        raise ValueError(f"{MANIFEST}: gate(s) not passed: {', '.join(failed)}")
    if key is not None:
        want = {"target": key["target"], "glibc": key["glibc"], "abi3": key["abi3"], "toolchain": key["toolchain"],
                "clippy": key["clippy"]}
        diff = sorted(k for k, v in want.items() if m.get(k) != v)
        if diff:
            raise ValueError(f"{MANIFEST}: built for {', '.join(f'{k}={m.get(k)!r}' for k in diff)}, not the exam's")
    return m


# ------------------------------------------------------------------------------------------------ the runtime
def _run(argv: list[str], timeout: float, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(argv, timeout=timeout, capture_output=True, text=True, stdin=subprocess.DEVNULL, **kw)


def toolchain_dir(version: str, host: str | None = None) -> Path:
    host = host or HOST_ARCH[os.uname().machine]
    return RUSTUP_HOME / "toolchains" / f"{version}-{host}"


def zig_dir() -> Path:
    z = shutil.which("zig") or str(Path.home() / ".local/bin/zig")
    return Path(os.path.realpath(z)).parent


def zigbuild_bin() -> Path:
    b = shutil.which("cargo-zigbuild") or str(Path.home() / ".cargo/bin/cargo-zigbuild")
    return Path(os.path.realpath(b))


def runtime_key(key: dict, lock: bytes) -> str:
    """The staged runtime's identity: the key, the lock, the replay tool and the clippy profile's settings file (a
    profile change restages: a runtime holds its clippy.toml)."""
    replay = (REPO / "night" / "jlreplay.py").read_bytes()
    toml = CLIPPY_PROFILES[key["clippy"]]["clippy_toml"].encode()
    h = hashlib.sha256(json.dumps([RT_VERSION, key, hashlib.sha256(lock).hexdigest(),
                                   hashlib.sha256(replay).hexdigest(), hashlib.sha256(toml).hexdigest()],
                                  sort_keys=True).encode())
    return h.hexdigest()[:12]


def _toml_settings(text: str) -> dict:
    import tomllib
    return tomllib.loads(text)


def profile_drift(rust_dir: Path, profile: str = "max-1") -> list[str]:
    """Where a library workspace's own lint settings and the lab's clippy profile disagree (D56: the lab's settings =
    jane-lib's, owned by the lab; the lab gate must never pass what the workspace's CI fails, nor the reverse):
    - clippy.toml: every setting equal (lists as sets), the arithmetic allow-list included;
    - [workspace.lints] in Cargo.toml: the clippy and rustc lints the profile denies are denied there, the ones it
      allows are allowed there, and nothing else is set there except `unsafe_code` (the lab enforces it by its source
      rule: `unsafe` only in the lab's crates).
    Empty = in step."""
    import tomllib
    rust_dir = Path(rust_dir)
    prof = CLIPPY_PROFILES[profile]
    out = []
    lab = _toml_settings(prof["clippy_toml"])
    p = rust_dir / "clippy.toml"
    ws = _toml_settings(p.read_text()) if p.is_file() else {}
    norm = lambda v: sorted(v) if isinstance(v, list) else v  # noqa: E731
    for k in sorted(set(lab) | set(ws)):
        if norm(lab.get(k)) != norm(ws.get(k)):
            out.append(f"clippy.toml {k}: the lab has {lab.get(k)!r}, the workspace {ws.get(k)!r}")
    try:
        lints = (tomllib.loads((rust_dir / "Cargo.toml").read_text()).get("workspace") or {}).get("lints") or {}
    except (OSError, ValueError) as e:
        return out + [f"Cargo.toml: not readable ({e})"]
    have: dict[str, str] = {}
    for tool, table in lints.items():
        for name, v in (table or {}).items():
            have[name if tool == "rust" else f"{tool}::{name}"] = v.get("level") if isinstance(v, dict) else v
    want = {**{x: "deny" for x in prof["deny"] if x != "warnings"}, **{x: "allow" for x in prof["allow"]}}
    for name in sorted(set(want) | set(have)):
        if name == "unsafe_code" and have.get(name) in ("deny", "forbid"):
            continue
        w, h = want.get(name), have.get(name)
        if w != ("deny" if h == "forbid" else h):
            out.append(f"lint {name}: the lab {w or 'does not set it'}, the workspace {h or 'does not set it'}")
    return out


def cargo_config(rust_root: str = S_RUST) -> str:
    return f"""# The lab's cargo settings: offline, the vendored crates only, {BUILD_JOBS} build jobs.
[source.crates-io]
replace-with = "vendored-sources"

[source.vendored-sources]
directory = "{rust_root}/vendor"

[net]
offline = true

[build]
jobs = {BUILD_JOBS}
"""


def sandbox_env(key: dict, rust: str = S_RUST, cache: str = S_CACHE, extra_path: str = "/work/bin:/opt/py/bin:/opt/phi")\
        -> dict:
    """The build environment (Jane's sandbox and the gate's): the pinned toolchain first on PATH, cargo's home, target
    dir and zig's caches under the cache dir (read-write), the lab's clippy settings, 4 jobs, no rustup."""
    del key   # the toolchain is the staged one; nothing else in the environment depends on the key
    return {"PATH": f"{rust}/bin:{rust}/toolchain/bin:{rust}/zig:{extra_path}:/usr/local/bin:/usr/bin:/bin",
            "CARGO_HOME": f"{cache}/cargo-home", "CARGO_TARGET_DIR": f"{cache}/target", "CARGO_BUILD_JOBS": str(BUILD_JOBS),
            "CARGO_TERM_COLOR": "never", "CARGO_NET_OFFLINE": "true", "ZIG_GLOBAL_CACHE_DIR": f"{cache}/zig",
            "XDG_CACHE_HOME": f"{cache}/xdg", "CLIPPY_CONF_DIR": f"{rust}/clippy",
            "CARGO_PROFILE_RELEASE_INCREMENTAL": "false",
            # the test build without debug info: a cold test build of jane-lib at 2 jobs with it outgrows a night's
            # memory (OOM in 1792M), without it peaks at ~1.3 GB anon; a test failure still names its file and line
            "CARGO_PROFILE_DEV_DEBUG": "0"}


def prepare_cache(dst: Path, warm: Path | None, rust_root: str = S_RUST) -> None:
    """A per-night build cache: the warm target dir (mtimes kept, so the vendored crates are not rebuilt), cargo's
    home with the lab's config, zig's caches. World-readable; the caller hands it to the sandbox user."""
    dst = Path(dst)
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    if warm is not None and Path(warm).is_dir():
        _run(["cp", "-a", "--no-preserve=ownership", str(warm), str(dst / "target")], timeout=900, check=True)
    else:
        (dst / "target").mkdir()
    for d in ("cargo-home", "zig", "xdg"):
        (dst / d).mkdir(exist_ok=True)
    (dst / "cargo-home" / "config.toml").write_text(cargo_config(rust_root))


@contextlib.contextmanager
def _flock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _host_paths(out: Path, tc: Path) -> None:
    """D110 ruling 2: where the toolchain and zig came from on the host, beside the runtime dir (never inside it: the
    runtime is Jane's /opt/rust, and KEY.json there names no host path)."""
    out.with_name(out.name + ".host.json").write_text(json.dumps({"toolchain_dir": str(tc), "zig": str(zig_dir())},
                                                                  indent=1))


def stage_runtime(key: dict, seed_lib: Path, root: Path, log=print, warm_runner=None) -> Path:
    """The Rust runtime for a key and a seed library, staged once (idempotent, flock + tmp dir + rename) as
    <root>/rust-<key12>/ {toolchain/, zig/, bin/cargo-zigbuild, vendor/, clippy/clippy.toml, replay.py, warm/, KEY.json}.
    `warm_runner(rt_dir, lib) -> Path` builds the warm cache (a gate run on the seed); None = no warm cache."""
    seed_lib = Path(seed_lib)
    bad = lint_rust(seed_lib)
    if bad:   # Jane's copy would have these lines redacted, and a redacted workspace does not build
        raise RuntimeError("the seed's Rust sources carry words the night's workspace may not show (each such line "
                           f"would be redacted in Jane's copy and the code would not build): {json.dumps(bad)[:600]}")
    lock = (seed_lib / LIB_RUST / "Cargo.lock").read_bytes()
    k = runtime_key(key, lock)
    out = Path(root) / f"rust-{k}"
    if (out / "READY").exists():
        return out
    with _flock(Path(root) / f".rust-{k}.lock"):
        if (out / "READY").exists():
            return out
        tmp = out.with_name(out.name + f".tmp-{os.getpid()}")
        if tmp.exists():
            shutil.rmtree(tmp)
        tmp.mkdir(parents=True)
        tc = toolchain_dir(key["toolchain"])
        if not (tc / "bin" / "cargo").exists():
            raise RuntimeError(f"toolchain {key['toolchain']} is not installed ({tc}); "
                               f"rustup toolchain install {key['toolchain']} --component clippy rustfmt")
        if not (tc / "lib" / "rustlib" / key["target"]).is_dir():
            raise RuntimeError(f"toolchain {key['toolchain']} has no {key['target']} std; "
                               f"rustup target add --toolchain {key['toolchain']} {key['target']}")
        t0 = time.time()
        lock_sha = hashlib.sha256(lock).hexdigest()
        donor, warm_ok = _same_build(Path(root), key, lock_sha)
        if donor is not None:   # same toolchain, crates and key; only the replay tool differs: hard links, no rebuild
            # (a donor of an older runtime version lends its toolchain and crates; its warm cache is rebuilt here)
            for sub in ("toolchain", "zig", "bin", "vendor") + (("warm",) if warm_ok else ()):
                _run(["cp", "-al", str(donor / sub), str(tmp / sub)], timeout=900, check=True)
            log(f"jl runtime {k}: toolchain, crates{' and warm cache' if warm_ok else ''} linked from {donor.name}")
        else:
            # the toolchain without sources and docs
            ign = shutil.ignore_patterns("rustc-src", "src", "doc", "rust-docs", "*.md")
            shutil.copytree(tc / "bin", tmp / "toolchain" / "bin")
            shutil.copytree(tc / "lib", tmp / "toolchain" / "lib", ignore=ign, symlinks=True)
            shutil.copytree(zig_dir(), tmp / "zig", symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
            (tmp / "bin").mkdir()
            shutil.copy2(zigbuild_bin(), tmp / "bin" / "cargo-zigbuild")
        shutil.copy2(REPO / "night" / "jlreplay.py", tmp / "replay.py")
        (tmp / "cargo-config.toml").write_text(cargo_config())
        (tmp / "clippy").mkdir()
        (tmp / "clippy" / "clippy.toml").write_text(CLIPPY_PROFILES[key["clippy"]]["clippy_toml"])
        log(f"jl runtime {k}: toolchain + zig in place in {time.time() - t0:.0f} s")
        if donor is not None and warm_ok:
            (tmp / "KEY.json").write_text(json.dumps({"key": key, "runtime": k, "rt_version": RT_VERSION,
                                                      "lock_sha256": lock_sha, "linked_from": donor.name}, indent=1))
            _host_paths(out, tc)
            _run(["chmod", "-R", "a+rX,go-w", str(tmp / "replay.py"), str(tmp / "KEY.json"), str(tmp / "cargo-config.toml"),
                  str(tmp / "clippy")],
                 timeout=60, check=True)
            tmp.rename(out)
            (out / "READY").write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n")
            return out
        if donor is None:   # the vendored registry for the seed's lock (network here, at staging time, never in a night)
            work = tmp / ".vendor-src"
            shutil.copytree(seed_lib / LIB_RUST, work, ignore=shutil.ignore_patterns("target"))
            env = {**os.environ, "CARGO_HOME": str(JLIB_CACHE / "cargo-home"), "RUSTUP_TOOLCHAIN": key["toolchain"],
                   "CARGO_TERM_COLOR": "never"}
            (JLIB_CACHE / "cargo-home").mkdir(parents=True, exist_ok=True)
            r = _run(["cargo", "vendor", "--locked", "--versioned-dirs", str(tmp / "vendor")], timeout=1800, cwd=work,
                     env=env)
            if r.returncode:
                raise RuntimeError(f"cargo vendor: rc {r.returncode}: {r.stderr[-800:]}")
            shutil.rmtree(work)
            log(f"jl runtime {k}: vendored {len(list((tmp / 'vendor').iterdir()))} crates")
        (tmp / "KEY.json").write_text(json.dumps({"key": key, "runtime": k, "rt_version": RT_VERSION,
                                                  "lock_sha256": hashlib.sha256(lock).hexdigest(),
                                                  **({"linked_from": donor.name} if donor is not None else {})},
                                                 indent=1))
        _host_paths(out, tc)
        _run(["chmod", "-R", "a+rX,go-w", str(tmp)], timeout=600, check=True)
        if out.exists():
            shutil.rmtree(out)
        tmp.rename(out)
        if warm_runner is not None:
            t1 = time.time()
            warm = warm_runner(out, seed_lib)
            if warm is not None and Path(warm).is_dir():
                if (out / "warm").exists():
                    shutil.rmtree(out / "warm")
                _run(["cp", "-a", "--no-preserve=ownership", str(warm), str(out / "warm")], timeout=900, check=True)
                _run(["chmod", "-R", "a+rX,go-w", str(out / "warm")], timeout=600, check=True)
            clean = getattr(warm_runner, "cleanup", None)
            if callable(clean):
                clean()
            log(f"jl runtime {k}: warm cache built in {time.time() - t1:.0f} s")
        (out / "READY").write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n")
    return out


# ------------------------------------------------------------------------------------------------ the gate
@dataclass
class GateBox:
    """Where the gate's steps run. `rust`, `cache`, `work`, `logs` = those dirs as the commands see them; `host_*` =
    the same dirs on the host (the driver copies in and reads results). LocalGate (tests) runs commands directly;
    BwrapGate (nights) in the night's sandbox (bubblewrap, user jane, no network)."""

    host_rust: Path
    host_cache: Path
    host_work: Path
    host_logs: Path
    rust: str = S_RUST
    cache: str = S_CACHE
    work: str = "/work"
    logs: str = S_LOGS

    def env(self, key: dict) -> dict:
        return sandbox_env(key, self.rust, self.cache, extra_path=f"{self.work}/bin:/opt/py/bin")

    def hand_over(self, path: Path) -> None:   # make a driver-written dir the build user's
        pass

    def reset_work(self) -> None:   # an empty work dir the driver can write into (the last run's files are gone)
        if self.host_work.exists():
            shutil.rmtree(self.host_work)
        self.host_work.mkdir(parents=True)

    def call(self, cmd: list[str], env: dict, timeout_s: float, cwd: str) -> tuple[int, str, str]:
        raise NotImplementedError


class LocalGate(GateBox):
    """No sandbox: the host paths are the commands' paths (tests, and the stand-in measurements)."""

    def __init__(self, host_rust: Path, host_cache: Path, host_work: Path, host_logs: Path, python: str | None = None):
        super().__init__(Path(host_rust), Path(host_cache), Path(host_work), Path(host_logs), rust=str(host_rust),
                         cache=str(host_cache), work=str(host_work), logs=str(host_logs))
        self.python = python or sys.executable

    def env(self, key: dict) -> dict:
        e = sandbox_env(key, self.rust, self.cache, extra_path=str(Path(self.python).parent))
        return {**{k: v for k, v in os.environ.items() if k in ("HOME", "LANG", "USER")}, **e}

    def call(self, cmd, env, timeout_s, cwd):
        if cmd and cmd[0] == "python3":
            cmd = [self.python, *cmd[1:]]
        try:
            r = subprocess.run(["timeout", "--kill-after=10", str(int(timeout_s)), *cmd], cwd=cwd, env=env,
                               capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout_s + 60)
            return r.returncode, r.stdout, r.stderr
        except subprocess.TimeoutExpired:
            return 124, "", "timed out"


class BwrapGate(GateBox):
    """The night's sandbox: /opt/rust (ro) = the staged runtime, /cache (rw), /work (rw) = the gate's own copy of the
    library, /logs (ro) = the pristine shift logs; the night's python runtime at /opt/py; no network."""

    def __init__(self, rt: Path, host_rust: Path, host_cache: Path, host_work: Path, host_logs: Path, home: Path,
                 slice: str | None = None):
        from night import sandbox as SB
        super().__init__(Path(host_rust), Path(host_cache), Path(host_work), Path(host_logs))
        uid, gid = SB.ensure_jane()
        Path(home).mkdir(parents=True, exist_ok=True)
        SB.chown_tree(Path(home))
        self.SB = SB
        self.sb = SB.Sandbox(rt=Path(rt), work=self.host_work, home=Path(home), uid=uid, gid=gid,
                             ro=[(self.host_rust, S_RUST), (self.host_logs, S_LOGS)], rw=[(self.host_cache, S_CACHE)],
                             slice=slice)

    def hand_over(self, path: Path) -> None:
        self.SB.chown_tree(Path(path), timeout=600)

    def reset_work(self) -> None:   # the last run's files belong to the build user: removed with sudo (floor only)
        if self.host_work.exists():
            self.SB.sudo_rm(self.host_work)
        self.host_work.mkdir(parents=True)

    def call(self, cmd, env, timeout_s, cwd):
        try:
            r = self.sb.call(cmd, timeout_s=timeout_s, network=False, env=env, cwd=cwd)
            return r.returncode, r.stdout, r.stderr
        except subprocess.TimeoutExpired:
            return 124, "", "timed out"


def _copy_fresh(src: Path, dst: Path) -> None:
    """Copy a tree with fresh mtimes (cargo then rebuilds every workspace crate from what is really there)."""
    shutil.copytree(src, dst, copy_function=shutil.copyfile, symlinks=False,
                    ignore=shutil.ignore_patterns("target", ".git", "__pycache__", "*.so"))


def short_errors(text: str, n: int = 6) -> list[str]:
    """The compiler's own lines (`path:line:col: error...` in cargo's short format), without cargo's chatter."""
    out = []
    for line in text.splitlines():
        s = line.strip()
        if re.match(r"^[\w./-]+\.rs:\d+:\d+: (error|warning)", s) or re.match(r"^error(\[E\d+\])?: ", s):
            if s.startswith(("error: could not compile", "error: aborting", "warning: build failed")):
                continue
            if s not in out:
                out.append(s[:300])
    return out[:n]


def elf_check(so: Path, module: str, glibc: str) -> list[str]:
    """Problems with a built extension for the robot's computer (empty = fine): x86-64, exports PyInit_<module>, links
    no libpython, needs no glibc symbol newer than the floor."""
    probs = []
    h = _run(["readelf", "-h", str(so)], timeout=60).stdout
    if "X86-64" not in h:
        m = re.search(r"Machine:\s*(.+)", h)
        probs.append(f"built for {m.group(1).strip() if m else 'another machine'}, not x86-64")
    d = _run(["readelf", "-d", "-W", str(so)], timeout=60).stdout
    if re.search(r"NEEDED.*libpython", d):
        probs.append("links libpython (an abi3 extension must not)")
    syms = _run(["readelf", "--dyn-syms", "-W", str(so)], timeout=120).stdout
    if not re.search(rf"\s(FUNC)\s+GLOBAL\s+DEFAULT\s+\d+\s+PyInit_{re.escape(module)}\b", syms):
        probs.append(f"does not export PyInit_{module}")
    v = _run(["readelf", "-V", "-W", str(so)], timeout=60).stdout
    need = sorted({tuple(int(x) for x in m.group(1).split(".")) for m in re.finditer(r"GLIBC_(\d+\.\d+(?:\.\d+)?)", v)})
    floor = tuple(int(x) for x in glibc.split("."))
    if need and need[-1][:2] > floor:
        probs.append(f"needs glibc {'.'.join(map(str, need[-1]))}, the robot's floor is {glibc}")
    return probs


def glibc_max(so: Path) -> str | None:
    v = _run(["readelf", "-V", "-W", str(so)], timeout=60).stdout
    need = sorted({tuple(int(x) for x in m.group(1).split(".")) for m in re.finditer(r"GLIBC_(\d+\.\d+(?:\.\d+)?)", v)})
    return ".".join(map(str, need[-1])) if need else None


def py_module(meta: dict, py_crate: str) -> tuple[str | None, list[str]]:
    """(the cdylib's module name, pyo3's resolved features) from `cargo metadata`."""
    name, feats = None, []
    pkgs = {p["id"]: p for p in meta.get("packages") or []}
    for p in pkgs.values():
        if p.get("name") == py_crate and p.get("source") is None:
            for t in p.get("targets") or []:
                if "cdylib" in (t.get("crate_types") or t.get("kind") or []):
                    name = t["name"].replace("-", "_")
    for node in (meta.get("resolve") or {}).get("nodes") or []:
        p = pkgs.get(node.get("id")) or {}
        if p.get("name") == "pyo3":
            feats = sorted(set(feats) | set(node.get("features") or []))
    return name, feats


GATE_WORDS = {
    "build": "the code does not build for the robot's computer (x86_64)",
    "clippy": "the code does not pass the lab's code checks (clippy at the lab's settings)",
    "test": "the library's own tests do not pass (cargo test on the whole workspace)",
    "replay": "the library fails the decision replay on today's shift logs",
    "style": "the library does not follow the lab's house style for shipped code",   # D110 ruling 5 (night.ship_style)
}

# D110 ruling 5 (exam night.ship_style "refuse", lineage 10+): the text files of a library that ships; the one allowed
# phrase is the checker module's name (night/run.py lint_tree, VEIL_DEBT.md item 1)
STYLE_SUFFIXES = (".rs", ".toml", ".py", ".md", ".json", ".txt")
STYLE_ALLOW = ("learning.novel.judges",)


def style_lines(lib: Path, limit: int = 20) -> list[str]:
    """D110 ruling 5: `<file>:<line>` of every line of the library's text files (the rust workspace, the loaders and
    any notes; build output and caches excluded) that carries a word of the Veil's vocabulary or an outside path. The
    words themselves are never returned (the gate's text must not teach the list). [] = clean."""
    from veil.logs import hits
    lib = Path(lib)
    out = []
    for p in sorted(lib.rglob("*")):
        rel = p.relative_to(lib)
        if not p.is_file() or p.suffix not in STYLE_SUFFIXES or {"target", "__pycache__", ".git"} & set(rel.parts):
            continue
        for i, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
            for a in STYLE_ALLOW:
                line = line.replace(a, "")
            if hits(line):
                out.append(f"{rel.as_posix()}:{i}")
                if len(out) >= limit:
                    return out
    return out


def style_text(lines: list[str]) -> str:
    """Jane's words for a style refusal: where, never which word."""
    more = "" if len(lines) < 20 else " (and more)"
    return (f"{len(lines)} line(s) use wording the lab does not allow in shipped code: " + ", ".join(lines[:8])
            + (f", +{len(lines) - 8}" if len(lines) > 8 else "") + more
            + ". Reword or remove those lines (comments included) and offer the library again.")


def tests_cap(recipe: dict | None) -> float:
    """The recipe's `tests_max_s` (seconds the tests may run), bounded; TESTS_MAX_S when unset or not a number."""
    v = (recipe or {}).get("tests_max_s", TESTS_MAX_S)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        v = TESTS_MAX_S
    lo, hi = TESTS_MAX_S_BOUNDS
    return float(min(hi, max(lo, v)))


def test_failures(out: str, err: str) -> dict:
    """What `cargo test --no-fail-fast` reports: {passed, failed: [(name, first error line)], targets: ["crate
    tests/x.rs", ...]} from its stdout (libtest's per-test output and `failures:` lists) and stderr (cargo's `Running`
    lines and `error: test failed` lines)."""
    passed = sum(int(m.group(1)) for m in re.finditer(r"^test result: \w+\. (\d+) passed", out, re.M))
    first: dict[str, str] = {}
    for m in re.finditer(r"^---- (.+?) stdout ----\n(.*?)(?=^---- .+? stdout ----$|^failures:$|\Z)", out, re.M | re.S):
        lines = [x.strip() for x in m.group(2).splitlines() if x.strip()]
        if lines and lines[0].startswith("thread '") and lines[0].endswith(":") and len(lines) > 1:
            lines = [f"{lines[0]} {lines[1]}"]   # a panic: where, then what
        line = lines[0] if lines else ""
        if "\\n" in line:   # an error's Debug text: its first line only
            line = line.split("\\n", 1)[0] + " ..."
        first[m.group(1)] = line[:240]
    names: list[str] = []
    for blk in re.finditer(r"^failures:\n((?:    \S.*\n?)+)", out, re.M):
        names += [x.strip() for x in blk.group(1).splitlines() if x.strip() and x.strip() not in names]
    for n in first:
        if n not in names:
            names.append(n)
    targets, cur = [], None
    for line in err.splitlines():
        t = line.strip()
        m = re.match(r"Running (.+?) \(", t) or re.match(r"Doc-tests (\S+)", t)
        if m:
            cur = m.group(1) if t.startswith("Running") else f"doc tests of {m.group(1)}"
            continue
        m = re.match(r"error: test failed, to rerun pass `-p (\S+)", t)
        if m:
            where = f"{m.group(1)} {cur}" if cur and not cur.startswith("doc tests") else (cur or m.group(1))
            if where not in targets:
                targets.append(where)
    return {"passed": passed, "failed": [(n, first.get(n, "")) for n in names], "targets": targets}


def tests_text(tf: dict, err: str) -> str:
    """The test stage's failure, in floor words: how many failed and where, then each test with its first error line."""
    if not tf["failed"]:
        e = short_errors(err) or [x for x in err.strip().splitlines() if x.strip()][-3:]
        return (f"the test run failed ({', '.join(tf['targets']) or 'no test named'}): " + " | ".join(e))[:900]
    head = f"{len(tf['failed'])} test(s) failed" + (f" ({', '.join(tf['targets'])})" if tf["targets"] else "")
    body = " | ".join(f"{n}: {line}" if line else n for n, line in tf["failed"][:6])
    more = f" | and {len(tf['failed']) - 6} more" if len(tf["failed"]) > 6 else ""
    return f"{head}: {body}{more}"[:1200]


def run_gate(lib: Path, box: GateBox, key: dict, log=print, base: Path | None = None,
             tests_max_s: float = TESTS_MAX_S, style: bool = False) -> dict:
    """The code gate on a library dir (see the module doc). -> {ok, failed: None|build|clippy|test|replay, text (floor
    language, for Jane and the report), steps: [{step, ok, wall_s, ...}], module, artifact: host path, sources_sha256,
    glibc_max, tests: {...}, replay: {...}}. Never raises for the library's own faults; raises only when the rig itself
    breaks."""
    lib = Path(lib)
    t0 = time.time()
    steps: list[dict] = []
    res: dict = {"ok": False, "failed": None, "text": "", "steps": steps, "module": None, "artifact": None,
                 "sources_sha256": None, "tests": None, "replay": None}
    tmax = 60 * float(key["build_max_min"])
    env = box.env(key)
    rust_cwd = f"{box.work}/lib/{LIB_RUST}"

    def fail(gate: str, detail: str) -> dict:
        res["failed"], res["text"] = gate, f"{GATE_WORDS[gate]}: {detail}".strip()
        res["wall_s"] = round(time.time() - t0, 1)
        log(f"code gate: {gate} failed: {detail[:300]}")
        return res

    def step(name: str, cmd: list[str], cwd: str = rust_cwd, timeout: float = tmax) -> tuple[int, str, str]:
        s = time.time()
        rc, out, err = box.call(cmd, env=env, timeout_s=timeout, cwd=cwd)
        steps.append({"step": name, "rc": rc, "ok": rc == 0, "wall_s": round(time.time() - s, 2)})
        return rc, out, err

    # 0. the gate's own copy of the library: fresh mtimes, no build output, no extension of Jane's
    work_lib = box.host_work / "lib"
    box.reset_work()
    if not (lib / LIB_RUST / "Cargo.toml").is_file():
        return fail("build", f"there is no {LIB_RUST}/Cargo.toml in the library")
    if style:   # D110 ruling 5 (exam night.ship_style): a vocabulary word in what would ship; before any build
        sl = style_lines(lib)
        if sl:
            steps.append({"step": "style", "rc": 1, "ok": False, "wall_s": 0.0, "lines": len(sl)})
            return fail("style", style_text(sl))
    res["sources_sha256"] = sources_sha(lib / LIB_RUST)
    work_lib.mkdir(parents=True)
    _copy_fresh(lib / LIB_RUST, work_lib / LIB_RUST)
    _copy_fresh(lib / "library", work_lib / "library")
    if (lib / "models").is_dir():
        shutil.copytree(lib / "models", work_lib / "models")
    box.hand_over(box.host_work)

    rc, out, err = step("metadata", ["cargo", "metadata", "--offline", "--format-version", "1"])
    if rc:
        e = short_errors(err) or [x for x in err.strip().splitlines() if x.strip()][-3:]
        return fail("build", "the workspace does not load: " + " | ".join(e)[:600])
    try:
        meta = json.loads(out)
    except ValueError:
        return fail("build", "the workspace does not load (cargo metadata gave no answer)")
    module, feats = py_module(meta, key["py_crate"])
    res["module"], res["pyo3_features"] = module, feats
    if module is None:
        return fail("build", f"the workspace has no {key['py_crate']} crate building a Python module (cdylib)")
    if f"abi3-{key['abi3']}" not in feats:
        return fail("build", f"{key['py_crate']} must build pyo3 with the stable ABI from Python "
                             f"{key['abi3'][2]}.{key['abi3'][3:]} (feature abi3-{key['abi3']}); it has "
                             f"{', '.join(f for f in feats if f.startswith('abi3')) or 'no abi3 feature'}")

    # 1. build: the x86_64 abi3 extension
    tgt = f"{key['target']}.{key['glibc']}"
    rc, out, err = step("build", ["cargo", "zigbuild", "--release", "--offline", "-p", key["py_crate"], "--target", tgt,
                                  "--message-format", "short"])
    if rc:
        e = short_errors(err) or [x for x in err.strip().splitlines() if x.strip()][-4:]
        n = sum(1 for x in err.splitlines() if re.match(r"^[\w./-]+\.rs:\d+:\d+: error", x.strip()))
        return fail("build", (f"{n} error(s); " if n else "") + " | ".join(e)[:900] if rc != 124 else
                    f"the build ran over {key['build_max_min']:g} min")
    so = box.host_cache / "target" / key["target"] / "release" / f"lib{module}.so"
    if not so.is_file():
        return fail("build", f"the build left no lib{module}.so")
    probs = elf_check(so, module, key["glibc"])
    if probs:
        return fail("build", "; ".join(probs))
    res["artifact"], res["glibc_max"] = str(so), glibc_max(so)

    # 2. clippy at maximum, and the lab's code rules: no group allow, the lab's crates untouched, unsafe only there
    ga = group_allows(work_lib / LIB_RUST)
    if ga:
        return fail("clippy", f"{len(ga)} place(s) switch off a whole group of checks; first: {ga[0]}")
    if base is not None and (Path(base) / LIB_RUST).is_dir():
        ch = lab_crate_changes(work_lib / LIB_RUST, Path(base) / LIB_RUST, key.get("lab_crates") or [])
        if ch:
            return fail("clippy", "the lab's crates are not the library's to change: " + "; ".join(ch))
    us = unsafe_outside(work_lib / LIB_RUST, key.get("lab_crates") or [])
    if us:
        return fail("clippy", f"`unsafe` code outside the lab's crates ({len(us)} place(s); first: {us[0]})")
    rc, out, err = step("clippy", ["cargo", "clippy", "--workspace", "--all-targets", "--offline", "--message-format",
                                   "short", "--", *clippy_args(key["clippy"])])
    if rc:
        if rc == 124:
            return fail("clippy", f"clippy ran over {key['build_max_min']:g} min")
        e = short_errors(err)
        n = sum(1 for x in err.splitlines() if re.match(r"^[\w./-]+\.rs:\d+:\d+: (error|warning)", x.strip()))
        return fail("clippy", f"{n} finding(s); first: " + " | ".join(e[:4])[:900] if e else
                    " | ".join(x for x in err.strip().splitlines()[-3:])[:600])
    steps[-1]["findings"] = 0

    # 3. the workspace's own tests, built for this machine (dev profile), then run under the recipe's cap
    rc, out, err = step("test-build", ["cargo", "test", "--workspace", "--locked", "--offline", "--no-run",
                                       "--message-format", "short"])
    if rc:
        if rc == 124:
            return fail("test", f"building the tests ran over {key['build_max_min']:g} min")
        return fail("test", "the tests do not build: " +
                    " | ".join(short_errors(err) or [x for x in err.strip().splitlines() if x.strip()][-3:])[:900])
    rc, out, err = step("test", ["cargo", "test", "--workspace", "--locked", "--offline", "--no-fail-fast",
                                 "--message-format", "short", "--", "--test-threads", str(BUILD_JOBS)],
                        timeout=tests_max_s)
    tf = test_failures(out, err)
    res["tests"] = {"passed": tf["passed"], "failed": [n for n, _ in tf["failed"]], "targets": tf["targets"],
                    "max_s": tests_max_s}
    steps[-1].update(passed=tf["passed"], failed=len(tf["failed"]))
    if rc == 124:
        done = f"; {tf['passed']} passed before that" if tf["passed"] else ""
        return fail("test", f"the tests ran over {tests_max_s:g} s (the recipe's tests_max_s){done}")
    if rc:
        return fail("test", tests_text(tf, err))

    # 4. the decision replay, with the library built for this machine, on the pristine shift logs
    rc, out, err = step("build-here", ["cargo", "build", "--release", "--offline", "-p", key["py_crate"],
                                       "--message-format", "short"])
    if rc:
        return fail("replay", "the library could not be built here for the replay: " +
                    " | ".join(short_errors(err) or err.strip().splitlines()[-2:])[:600])
    # the replay's library = the loaders + models + the module built here, assembled by the build user
    rc, out, err = step("stage-replay", ["/bin/sh", "-c",
                                         f"set -e; rm -rf replay; mkdir -p replay/library; cp lib/library/*.py "
                                         f"replay/library/; cp {box.cache}/target/release/lib{module}.so "
                                         f"replay/library/{module}.abi3.so; if [ -d lib/models ]; then "
                                         f"cp -r lib/models replay/models; fi"], cwd=box.work, timeout=120)
    if rc:
        return fail("replay", "the library built here could not be staged for the replay: " + err.strip()[-300:])
    rc, out, err = step("replay", ["python3", f"{box.rust}/replay.py", "--lib", f"{box.work}/replay", "--logs",
                                   box.logs, "--out", f"{box.work}/replay.json", "--p95-ms",
                                   f"{key['replay_p95_ms']:g}"], cwd=box.work)
    rp = box.host_work / "replay.json"
    rep = None
    if rp.is_file():
        try:
            rep = json.loads(rp.read_text())
        except ValueError:
            rep = None
    res["replay"] = {k: (rep or {}).get(k) for k in ("ok", "summary", "points", "by_kind", "ms", "changed",
                                                     "twice_checked", "n_failures", "failures", "version", "notes")}
    if rc == 124:
        return fail("replay", "the replay ran over its time")
    if rep is None:
        return fail("replay", "the replay did not finish: " + " | ".join(err.strip().splitlines()[-3:])[:500])
    if rc or not rep.get("ok"):
        return fail("replay", str(rep.get("summary") or "failed"))
    res["ok"], res["wall_s"] = True, round(time.time() - t0, 1)
    res["text"] = (f"code checks passed: builds for the robot ({key['target']}, glibc <= {key['glibc']}), clippy clean, "
                   f"{tf['passed']} tests pass, replay: {rep.get('summary')}")
    log(f"code gate: ok in {res['wall_s']} s ({', '.join(f'{s['step']} {s['wall_s']}s' for s in steps)})")
    return res


def install_artifact(lib: Path, gate: dict, key: dict) -> dict:
    """After a passing gate: the built artifact into library/<module>.abi3.so (anything else built in library/
    removed), rust/target removed, library/build.json written. -> the manifest."""
    lib = Path(lib)
    for p in (lib / "library").glob("*.so"):
        p.unlink()
    shutil.rmtree(lib / LIB_RUST / "target", ignore_errors=True)
    name = f"{gate['module']}.abi3.so"
    dst = lib / "library" / name
    shutil.copyfile(gate["artifact"], dst)
    os.chmod(dst, 0o644)
    m = {"format": MANIFEST_FORMAT, "module": gate["module"], "artifact": f"library/{name}",
         "sha256": sha256_file(dst), "bytes": dst.stat().st_size, "target": key["target"], "glibc": key["glibc"],
         "glibc_max_needed": gate.get("glibc_max"), "abi3": key["abi3"], "toolchain": key["toolchain"],
         "clippy": key["clippy"], "py_crate": key["py_crate"], "sources_sha256": sources_sha(lib / LIB_RUST),
         "lock_sha256": sha256_file(lib / LIB_RUST / "Cargo.lock") if (lib / LIB_RUST / "Cargo.lock").is_file() else None,
         "gates": {"build": {"ok": True, "wall_s": _wall(gate, "build")},
                   "clippy": {"ok": True, "wall_s": _wall(gate, "clippy"), "profile": key["clippy"]},
                   "test": {"ok": True, "wall_s": _wall(gate, "test"), "build_s": _wall(gate, "test-build"),
                            "passed": (gate.get("tests") or {}).get("passed")},
                   "replay": {"ok": True, "wall_s": _wall(gate, "replay"),
                              "summary": (gate.get("replay") or {}).get("summary"),
                              "points": (gate.get("replay") or {}).get("points"),
                              "p95_ms": ((gate.get("replay") or {}).get("ms") or {}).get("p95")}},
         "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if m["sources_sha256"] != gate.get("sources_sha256"):
        raise RuntimeError("the library's sources changed while the gate ran")
    (lib / MANIFEST).write_text(json.dumps(m, indent=1) + "\n")
    return m


def _wall(gate: dict, name: str) -> float | None:
    return next((s["wall_s"] for s in gate.get("steps") or [] if s["step"] == name), None)


@dataclass
class CodeGate:
    """The night's code gate service: called by the rehearsal service (night/spool.py `code_gate`) on every library
    Jane asks to rehearse, one at a time. `box_for(n) -> GateBox`."""

    key: dict
    box_for: object
    base: Path | None = None     # the night's input library (the lab's crates must stay as they are there)
    tests_max_s: float = TESTS_MAX_S   # the recipe's tests_max_s (tests_cap)
    style: bool = False          # D110 ruling 5: exam night.ship_style "refuse" (absent: the gate as before)
    on_event: object = None
    log: object = print
    runs: list = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)
    # G1 (diag/gate-cache.md): fn() -> None, the gate's build cache back to the lab's read-only warm base (the night's
    # first prepare_cache, again). The gate runs the offer's unscanned code (build scripts, proc macros, tests, the
    # replay) with that cache writable, so the cache is kept for the next offer only when this one was accepted
    # (accepted(n): its gate passed AND its draft scan passed, the rehearsal service's call); after a failed gate, a
    # scan refusal, or a rig error, the next gate starts from the base. None: the cache lasts the night (as before).
    reset: object = None
    clean: bool = True           # the cache holds only the base and accepted offers' writes
    # the number of the LAST gate call if that call passed and returned; None while a gate runs and after a call that
    # failed or raised (no run row): accepted(n) binds to the last call, not to runs[-1] (review F1)
    passed_n: object = field(default=None, init=False)

    def accepted(self, n: int) -> None:
        """Offer n passed the gate and the draft scan (or the night has no draft scan): its cache state may stay."""
        with self.lock:
            if self.passed_n == n:
                self.clean = True

    def __call__(self, snap: Path, n: int) -> dict:
        with self.lock:
            t0 = time.time()
            reset_s = None
            self.passed_n = None
            try:
                if self.reset is not None and not self.clean:   # G1: nothing of an unaccepted offer is built on
                    self.reset()
                    reset_s = round(time.time() - t0, 1)
                    self.log(f"code gate: build cache back to the lab's base in {reset_s} s")
                self.clean = self.reset is None   # from here the cache holds this offer's unscanned writes
                g = run_gate(Path(snap), self.box_for(n), self.key, log=self.log, base=self.base,
                             tests_max_s=self.tests_max_s, **({"style": True} if self.style else {}))
            except Exception as e:  # noqa: BLE001 - the rig broke, not the library: an error, not a refusal
                g = {"ok": False, "failed": None, "error": f"{type(e).__name__}: {e}"[:300], "steps": [],
                     "text": "the code checks could not run (the rig failed); this does not count against you"}
            if self.reset is not None and not g.get("error") and \
                    not any(s.get("step") != "style" for s in g.get("steps") or []):
                self.clean = True   # refused before any command ran in the gate's sandbox (style, no Cargo.toml)
            g["text"] = floor_text(g.get("text") or "")
            row = {"n": n, "ok": g["ok"], "failed": g.get("failed"), "error": g.get("error"), "text": g["text"][:1200],
                   "steps": g.get("steps"), "wall_s": round(time.time() - t0, 1), "sources_sha256": g.get("sources_sha256")}
            if self.reset is not None:
                row["cache_reset_s"] = reset_s
            if g["ok"]:
                m = install_artifact(Path(snap), g, self.key)
                row.update(artifact_sha256=m["sha256"], bytes=m["bytes"], module=m["module"],
                           glibc_max_needed=m["glibc_max_needed"], replay=m["gates"]["replay"])
            self.runs.append(row)
            self.passed_n = n if g["ok"] else None
            if self.on_event:
                self.on_event({"what": "code-gate", **{k: v for k, v in row.items() if k != "steps"},
                               "step_s": {s["step"]: s["wall_s"] for s in g.get("steps") or []}})
            return {"ok": g["ok"], "gate": g.get("failed"), "text": g["text"], "error": g.get("error")}

    def summary(self) -> dict:
        last = self.runs[-1] if self.runs else None
        return {"key": self.key, "runs": self.runs, "n": len(self.runs), "passed": sum(1 for r in self.runs if r["ok"]),
                "last": last}


# ------------------------------------------------------------------------------------------------ Jane's workspace
COMMENT = {".rs": "// ", ".toml": "# ", ".lock": "# ", ".py": "# ", ".sh": "# ", ".yml": "# ", ".yaml": "# "}


def copy_library(pkg: Path, w, rel: str = "lib") -> dict:
    """A Rust library package -> <workspace>/<rel>/ as Jane's working copy: the loader(s) library/*.py (veiled as the
    Python library's are), library/build.json, the workspace rust/ (text files, a forbidden line replaced by a comment
    saying so; never target/ or a built module), models/ (every file; json and text veiled)."""
    from veil.logs import REDACTED, Violation, hits
    from veil.reading import veil_python
    pkg = Path(pkg)
    out = {"py": [], "rust": [], "models": [], "skipped": [], "redacted_lines": 0}
    for p in sorted((pkg / "library").glob("*.py")):
        w.text(f"{rel}/library/{p.name}", veil_python(p.read_text(), is_test=p.name.startswith("test_")), code=True)
        out["py"].append(p.name)
    if not (pkg / "library" / "__init__.py").exists():
        w.text(f"{rel}/library/__init__.py", "")
    if (pkg / MANIFEST).is_file():
        w.text(f"{rel}/{MANIFEST}", (pkg / MANIFEST).read_text())
    rd = pkg / LIB_RUST
    for p in source_files(rd) if rd.is_dir() else []:
        r = p.relative_to(rd).as_posix()
        try:
            text = p.read_text()
        except UnicodeDecodeError:
            out["skipped"].append(f"{LIB_RUST}/{r}")
            continue
        lead = COMMENT.get(p.suffix, "")
        lines, bad = [], 0
        for line in text.split("\n"):
            h = hits(line)
            if h:
                bad += 1
                ind = line[:len(line) - len(line.lstrip())]
                w.violations.append(Violation(f"{rel}/{LIB_RUST}/{r}", sorted({x.lower() for x in h}), "redacted line", 1))
                line = ind + lead + REDACTED
            lines.append(line)
        out["redacted_lines"] += bad
        w.text(f"{rel}/{LIB_RUST}/{r}", "\n".join(lines))
        out["rust"].append(r)
    md = pkg / "models"
    if md.is_dir():
        for p in sorted(x for x in md.rglob("*") if x.is_file()):
            r = p.relative_to(md).as_posix()
            if p.suffix == ".json":
                try:
                    w.json(f"{rel}/models/{r}", json.loads(p.read_text()), indent=None)
                    out["models"].append(r)
                    continue
                except ValueError:
                    pass
            if p.suffix in (".txt", ".md"):
                w.text(f"{rel}/models/{r}", p.read_text(errors="replace"))
            else:
                dst = w._path(f"{rel}/models/{r}")
                if dst is None:
                    out["skipped"].append(f"models/{r}")
                    continue
                dst.write_bytes(p.read_bytes())
                w.written += 1
            out["models"].append(r)
    return out


# D93: lab-check's step 4 runs the same replay (the runtime's replay.py, unchanged: the gate's copy and the runtime
# key stay as they are) through this wrapper, which also counts per work order the monitor + decide answers L2 on would
# hand to Jev (floor.escalation l1_unsure: no answer; monitor not `confident`; decide `confident` False) for the new
# library, next to the current library's count on the same logged questions (calls.jsonl `src` "l2": handed on to Jev
# on today's shifts). The tally never changes the replay's verdict or report; if it fails, only the counts are missing.
LAB_UNSURE_PY = r'''import json, sys
sys.path.insert(0, "@S_RUST@")
import replay as R
lib, logs, out, p95, txt = sys.argv[1:6]
tally, cur = {}, {}
try:
    _ca, _sp = R.call_args, R.shape_problem

    def call_args(row, *a, **k):
        cur["row"] = row
        return _ca(row, *a, **k)

    def shape_problem(kind, ans):
        try:
            row = cur.get("row") or {}
            if kind in ("monitor", "decide") and row.get("kind") == kind:
                t = tally.setdefault(str(row.get("work_order") or "-"), [0, 0, 0])
                t[0] += 1
                d = ans if isinstance(ans, dict) else None
                t[1] += d is None or not (d.get("confident") if kind == "monitor" else d.get("confident", True))
                t[2] += row.get("src") == "l2"
        except Exception:
            pass
        return _sp(kind, ans)

    R.call_args, R.shape_problem = call_args, shape_problem
except AttributeError:
    tally = None
rc = R.main(["--lib", lib, "--logs", logs, "--out", out, "--p95-ms", p95])
try:
    if tally:
        asked = sum(t[0] for t in tally.values())
        new, old = sum(t[1] for t in tally.values()), sum(t[2] for t in tally.values())
        rows = sorted(tally.items(), key=lambda x: (-(x[1][1] - x[1][2]), x[0]))
        L = [f"not sure per order on today's logged questions (monitor + decide, {asked} replayed): new = this "
             f"library here, current = handed on to Jev on today's shifts; total new {new}, current {old}"]
        L += [f"  {wo}  new {t[1]}  current {t[2]}  (of {t[0]})" for wo, t in rows[:10] if t[1] or t[2]]
        L.append("  (today's questions only: an order that loops longer on the rig asks more there; rehearse "
                 "--orders checks it)")
        with open(txt, "w") as f:
            f.write("\n".join(L) + "\n")
except Exception:
    pass
sys.exit(rc)
'''


def lab_check_script(key: dict, tests_max_s: float = TESTS_MAX_S) -> str:
    """bin/lab-check: the gate's four checks as Jane runs them herself (her own shift-log copy, her own cache)."""
    cap = float(tests_max_s)
    clip = " ".join(clippy_args(key["clippy"]))
    tgt = f"{key['target']}.{key['glibc']}"
    return f"""#!/bin/bash
# lab-check: the lab's four code checks on a library folder (default /work/lib), as the rehearsal rig runs them
# before every rehearsal: 1. it builds for the robot's computer, 2. clippy at the lab's settings (every warning is an
# error), 3. the workspace's own tests pass (cargo test, at most {cap:g} s to run them), 4. the decision replay: every
# question of today's shift logs through the library built for this machine.
#   timeout 900 lab-check [LIB]
set -uo pipefail
LIB=$(cd "${{1:-/work/lib}}" && pwd) || exit 2
cd "$LIB/rust" || {{ echo "lab-check: no $LIB/rust"; exit 2; }}
MOD=$(cargo metadata --offline --no-deps --format-version 1 2>/dev/null | python3 -c '
import json, sys
m = json.load(sys.stdin)
for p in m["packages"]:
    if p["name"] == "{key['py_crate']}":
        for t in p["targets"]:
            if "cdylib" in t.get("crate_types", t.get("kind", [])):
                print(t["name"].replace("-", "_"))
')
[ -n "$MOD" ] || {{ echo "lab-check: no {key['py_crate']} crate building a Python module"; exit 1; }}
echo "1/4 build for the robot ({tgt}) ..."
cargo zigbuild --release --offline -p {key['py_crate']} --target {tgt} --message-format short 2>/tmp/lab-check.build
rc=$?; grep -E '^[^ ]+\\.rs:[0-9]+:[0-9]+: (error|warning)|^error' /tmp/lab-check.build | head -30
[ $rc -eq 0 ] || {{ echo "FAILED: build (full output: /tmp/lab-check.build)"; exit 1; }}
echo "2/4 clippy at the lab's settings ..."
cargo clippy --workspace --all-targets --offline --message-format short -- {clip} 2>/tmp/lab-check.clippy
rc=$?; grep -E '^[^ ]+\\.rs:[0-9]+:[0-9]+: (error|warning)|^error' /tmp/lab-check.clippy | head -40
[ $rc -eq 0 ] || {{ echo "FAILED: clippy (full output: /tmp/lab-check.clippy)"; exit 1; }}
echo "3/4 the workspace's tests ..."
cargo test --workspace --locked --offline --no-run --message-format short 2>/tmp/lab-check.testbuild || {{
  grep -E '^[^ ]+\\.rs:[0-9]+:[0-9]+: error|^error' /tmp/lab-check.testbuild | head -20; echo "FAILED: the tests do not build"
  exit 1; }}
timeout --kill-after=10 {int(cap)} cargo test --workspace --locked --offline --no-fail-fast --message-format short \\
  -- --test-threads {BUILD_JOBS} >/tmp/lab-check.test 2>&1
rc=$?; grep -E -A2 '^---- .* stdout ----$' /tmp/lab-check.test | head -40
grep -E '^test result: FAILED|^error: test failed' /tmp/lab-check.test | head -20
[ $rc -eq 124 ] && {{ echo "FAILED: the tests ran over {cap:g} s"; exit 1; }}
[ $rc -eq 0 ] || {{ echo "FAILED: tests (full output: /tmp/lab-check.test)"; exit 1; }}
echo "4/4 decision replay on today's shift logs ..."
cargo build --release --offline -p {key['py_crate']} --message-format short 2>/tmp/lab-check.here || {{
  grep -E '^[^ ]+\\.rs:[0-9]+:[0-9]+: error|^error' /tmp/lab-check.here | head -20; echo "FAILED: build here"; exit 1; }}
rm -rf /tmp/lab-check-lib && mkdir -p /tmp/lab-check-lib/library
cp "$LIB"/library/*.py /tmp/lab-check-lib/library/
cp "$CARGO_TARGET_DIR/release/lib$MOD.so" "/tmp/lab-check-lib/library/$MOD.abi3.so"
[ -d "$LIB/models" ] && cp -r "$LIB/models" /tmp/lab-check-lib/models
rm -f /tmp/lab-check.unsure.txt
python3 - /tmp/lab-check-lib /work/shiftlogs /tmp/lab-check.replay.json {key['replay_p95_ms']:g} \\
  /tmp/lab-check.unsure.txt <<'PY'
{LAB_UNSURE_PY.replace("@S_RUST@", S_RUST)}PY
rc=$?
python3 -c 'import json; d = json.load(open("/tmp/lab-check.replay.json")); print(d.get("summary")); [print("  ", f) for f in d.get("failures", [])[:5]]'
[ $rc -eq 0 ] || {{ echo "FAILED: replay (details: /tmp/lab-check.replay.json)"; exit 1; }}
[ -s /tmp/lab-check.unsure.txt ] && cat /tmp/lab-check.unsure.txt
echo "lab-check: all four passed. The robot's copy is built by the rehearsal rig from this source."
"""


_LIB_PARA = re.compile(r"- `lib/`: your library as the robot runs it today\..*?(?=- `reference/`)", re.S)
_PY_PARA = re.compile(r"Python: `python3` has numpy.*?No network\.\n", re.S)
_SHIP_PARA = re.compile(r"What ships: in the morning lab ops ships the `lib/` your LAST rehearsal ran, only if that "
                        r"rehearsal covered at least\n(\d+) orders, its wins minus losses is at least (-?\d+), it contains "
                        r"`library/r(\d+)\.py`, and `test_r\d+\.py` passes\.\nOtherwise the robot keeps r(\d+)\. Changes "
                        r"you make after your last rehearsal do not ship\.")


def readme(text: str, k: int, key: dict, tests_max_s: float = TESTS_MAX_S) -> str:
    """The night README (night/run.py readme) for a Rust library: the `lib/` bullet, the Python paragraph and the
    ship paragraph replaced; everything else (rehearsals, repeats, the hard cap, handing on) as it is."""
    k1 = k + 1
    lib = (f"- `lib/`: your library as the robot runs it today. `lib/rust/` is its source: a cargo workspace (the crates "
           f"and\n  what each holds are in its Cargo.toml files). `lib/library/r{k}.py` is the one-line loader the robot "
           f"imports\n  (`make(sup)` returns the compiled library); `lib/library/build.json` records the compiled module "
           f"the robot runs\n  (its sha256, the source it was built from, the checks it passed); `lib/models/` holds the "
           f"checker weights\n  (safetensors) and their notes. Tonight you change the source. Write "
           f"`lib/library/r{k1}.py` next to r{k}.py: the same\n  loader with version \"r{k1}\". The compiled module in "
           f"`lib/library/` is put there by the rehearsal rig; anything you\n  build goes to /cache, never into lib/.\n")
    py = (f"Building: the pinned Rust toolchain is on your PATH (`cargo`, `cargo clippy`, `cargo zigbuild`), with every "
          f"crate the\nworkspace may use already in the lab's offline store: no network, and a crate that is not "
          f"stocked cannot be added.\n`timeout 900 lab-check` runs the lab's four code checks on lib/ exactly as the "
          f"rehearsal rig does before every\nrehearsal: it builds for the robot's computer ({key['target']}), runs "
          f"clippy at the lab's settings (every warning is\nan error), runs the workspace's own tests (`cargo test "
          f"--workspace`: every test passes, in at most {tests_max_s:g} s;\nkeep the tests in step with the code you "
          f"change) and replays every question of today's shift logs "
          f"through the library built for this machine (each\nanswer in shape, a second copy given the same questions gives the same answers, "
          f"the decisions' p95 at most {key['replay_p95_ms']:g} ms). `python3` has numpy, torch,\ntorchvision, PIL and scikit-learn "
          f"for training checkers on today's frames; the robot runs them in the compiled\nlibrary from safetensors "
          f"weights. Builds share the night's memory with everything else you run: a rebuild after an edit takes a few\n"
          f"hundred MB, a rebuild of every crate about 1.3 GB. There is no GPU here. No network.\n")
    out, n1 = _LIB_PARA.subn(lib, text, count=1)
    out, n2 = _PY_PARA.subn(py, out, count=1)

    def ship(m: re.Match) -> str:
        return (f"What ships: before every rehearsal the rig runs the four code checks on the library you name; one "
                f"that fails a\ncheck is not rehearsed (the answer says which check and why) and does not use up a "
                f"rehearsal. In the\nmorning lab ops ships the `lib/` your LAST rehearsal ran, only if that rehearsal "
                f"covered at least {m.group(1)} orders,\nits wins minus losses is at least {m.group(2)} and it contains "
                f"`library/r{m.group(3)}.py`; the compiled module that ships is\nthe one the rig built from your source "
                f"for that rehearsal. Otherwise the robot keeps r{m.group(4)}. Changes you make after\nyour last "
                f"rehearsal do not ship.")

    out, n3 = _SHIP_PARA.subn(ship, out, count=1)
    if (n1, n2, n3) != (1, 1, 1):
        raise ValueError(f"jlbuild.readme: the night README changed shape ({n1}, {n2}, {n3}); update the anchors")
    return out


API_NOTE = """

## The compiled library (the robot runs it through `library/rK.py`)

The library is the cargo workspace in `lib/rust/`; the loader `library/rK.py` imports the compiled module and its
`make(sup)` returns the object the robot holds. That object has the five methods above with the same arguments and
the same answers: `monitor`, `hold`, `accept`, `decide` (a recovery may come back as a `run(sup, ex)` callable) and
`default_decide`. Nothing else of the Python base class exists on it.

**On the robot the checkers may run on its GPU**, with the CPU as the fallback, and a checker answers a frame it has
already seen from an exact cache of its inputs, so repeated frames cost almost nothing. The robot interface and the
GPU runtime are the lab's crates (`jl-py`, `jl-gpu`): read them, never change them; a library that changes them is
not rehearsed. `unsafe` code is allowed only there.

**An unsure monitor or hold answer is still applied when nobody else is asked.** With Jev not on the line (the
rehearsal rig, and shifts that run the fast layer alone), the robot uses the library's `monitor` / `hold` answer
even when it carries `confident: False`: an unsure "hand in the work area" pauses the arm like a sure one, for up to
8 s, asked again every cycle, so unsure votes cost time on every such shift. Where the library cannot tell, no
answer (`None`: the routine's own behaviour) or no hand is often better than an unsure hold.
"""


def api_reference(text: str) -> str:
    """reference/library-api.md for a Rust library: the Python interface it mirrors, then how the compiled library
    stands in for it and what an unsure monitor / hold answer does when nobody else is asked."""
    return text.rstrip("\n") + API_NOTE


def pristine_logs(shiftlogs: Path, dst: Path) -> dict:
    """The gate's copy of the night's shift logs (calls.jsonl, each order's order.json and frames), taken before Jane
    starts: a real copy (never hard links: the workspace becomes Jane's), read-only to the sandbox."""
    shiftlogs, dst = Path(shiftlogs), Path(dst)
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    n = 0
    shutil.copyfile(shiftlogs / "calls.jsonl", dst / "calls.jsonl")
    for od in sorted(x for x in shiftlogs.iterdir() if x.is_dir()):
        if (od / "order.json").is_file():
            (dst / od.name).mkdir()
            shutil.copyfile(od / "order.json", dst / od.name / "order.json")
            if (od / "frames").is_dir():
                shutil.copytree(od / "frames", dst / od.name / "frames")
            n += 1
    _run(["chmod", "-R", "a+rX,go-w", str(dst)], timeout=300, check=True)
    with open(dst / "calls.jsonl") as f:
        return {"orders": n, "rows": sum(1 for _ in f)}


def floor_text(text: str) -> str:
    """A gate text as Jane may read it: every forbidden word or outside path replaced (never refused outright, so she
    still learns which check failed and where)."""
    from veil.logs import REDACTED, hits
    for h in sorted(set(hits(text)), key=len, reverse=True):
        text = re.sub(re.escape(h), REDACTED, text, flags=re.IGNORECASE)
    return text


def lint_rust(lib: Path) -> dict:
    """Forbidden words in a library's Rust sources and toml files (night/run.py lint_tree reads .py/.md/.json/.txt)."""
    from veil.logs import hits
    out = {}
    rd = Path(lib) / LIB_RUST
    for p in source_files(rd) if rd.is_dir() else []:
        if p.suffix in (".rs", ".toml"):
            h = hits(p.read_text(errors="replace"))
            if h:
                out[f"{LIB_RUST}/{p.relative_to(rd).as_posix()}"] = sorted({w.lower() for w in h})
    return out


def lock_packages(lock: Path) -> set[str]:
    """`name-version` of every registry package in a Cargo.lock (what the vendored store must hold)."""
    out, cur = set(), {}
    for line in Path(lock).read_text().splitlines() + ["[[package]]"]:
        line = line.strip()
        if line == "[[package]]":
            if cur.get("source", "").startswith("registry+"):
                out.add(f"{cur.get('name')}-{cur.get('version')}")
            cur = {}
        else:
            m = re.fullmatch(r'(name|version|source) = "([^"]*)"', line)
            if m:
                cur[m.group(1)] = m.group(2)
    return out


def _same_build(root: Path, key: dict, lock_sha: str) -> tuple[Path | None, bool]:
    """(donor, warm_ok): a READY runtime with a warm cache for the same key and Cargo.lock (only its replay tool may
    differ): staging a new replay tool links its toolchain, crates and (warm_ok: same runtime version) warm cache
    instead of building them again. A donor of another runtime version lends its toolchain and crates only (its warm
    cache predates what this version builds, e.g. jlrt-1 has no test build)."""
    found = []
    for d in sorted(Path(root).glob("rust-*"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            k = json.loads((d / "KEY.json").read_text())
        except (OSError, ValueError):
            continue
        if ((d / "READY").exists() and (d / "warm").is_dir() and (d / "vendor").is_dir() and k.get("key") == key
                and k.get("lock_sha256") == lock_sha):
            found.append((d, k.get("rt_version") == RT_VERSION))
    for d, same in found:
        if same:
            return d, True
    return (found[0][0], False) if found else (None, False)


def find_runtime(key: dict, lib: Path, root: Path) -> Path | None:
    """A staged runtime (READY) for this key whose vendored store holds every crate the library's Cargo.lock names, and
    whose replay tool is the current one. Later nights reuse the seed's runtime as long as Jane's lock stays within it."""
    lock = Path(lib) / LIB_RUST / "Cargo.lock"
    need = lock_packages(lock) if lock.is_file() else set()
    replay = (REPO / "night" / "jlreplay.py").read_bytes()
    for d in sorted(Path(root).glob("rust-*"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            k = json.loads((d / "KEY.json").read_text())
        except (OSError, ValueError):
            continue
        if not (d / "READY").exists() or k.get("key") != key or k.get("rt_version") != RT_VERSION:
            continue
        if not (d / "replay.py").is_file() or (d / "replay.py").read_bytes() != replay:
            continue
        ct = d / "clippy" / "clippy.toml"
        if not ct.is_file() or ct.read_text() != CLIPPY_PROFILES[key["clippy"]]["clippy_toml"]:
            continue   # staged with another clippy profile text
        have = {x.name for x in (d / "vendor").iterdir()} if (d / "vendor").is_dir() else set()
        if need <= have:
            return d
    return None


def ship_verify(snap: Path, key: dict) -> tuple[bool, str]:
    """The ship rule's code part for the library a night would ship: the manifest checks (check_manifest), the test
    stage included (the Rust counterpart of the Python night's test_rK+1.py)."""
    try:
        check_manifest(Path(snap), key, require=("build", "clippy", "test", "replay"))
    except ValueError as e:
        return False, f"the compiled library does not match its record: {e}"
    return True, "ok"


# ------------------------------------------------------------------------------------------------ CLI
def _exam_key(path: str | None) -> dict:
    p = Path(path or os.environ.get("JH_EXAM") or REPO / "pack" / "exam.json")
    k = ((json.loads(p.read_text()).get("night") or {}).get("library"))
    return check_key(k if k is not None else {})


def bwrap_box(rt: Path, rust_rt: Path, base: Path, logs: Path) -> BwrapGate:
    base.mkdir(parents=True, exist_ok=True)
    return BwrapGate(rt, rust_rt, base / "cache", base / "work", logs, base / "home")


def warm_with(rt: Path, scratch: Path, log=print):
    """A warm_runner for stage_runtime: build the seed in the gate's sandbox at the gate's paths (so later builds
    reuse every vendored crate), clippy included; no replay. Returns the warm target dir."""
    def run(rust_rt: Path, seed: Path) -> Path:
        if scratch.exists():
            subprocess.run(["sudo", "-n", "rm", "-rf", "--one-file-system", str(scratch)], timeout=600, check=True)
        scratch.mkdir(parents=True)
        (scratch / "logs").mkdir()
        (scratch / "logs" / "calls.jsonl").write_text("")
        prepare_cache(scratch / "cache", None)
        box = bwrap_box(rt, rust_rt, scratch, scratch / "logs")
        box.hand_over(scratch / "cache")
        key = json.loads((rust_rt / "KEY.json").read_text())["key"]
        g = run_gate(seed, box, key, log=log)   # the warm cache: release (both targets), clippy and the test build
        if g.get("failed") not in (None, "test", "replay"):
            raise RuntimeError(f"warm build of the seed failed at {g['failed']}: {g['text'][:600]}")
        subprocess.run(["sudo", "-n", "chown", "-R", f"{os.getuid()}:{os.getgid()}", str(scratch / "cache")],
                       timeout=600, check=True)
        return scratch / "cache" / "target"

    def cleanup() -> None:   # the warm target was copied into the runtime: the scratch (~1.5 GB) goes
        if scratch.exists():
            subprocess.run(["sudo", "-n", "rm", "-rf", "--one-file-system", str(scratch)], timeout=600, check=False)
    run.cleanup = cleanup
    return run


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m night.jlbuild")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stage", help="stage the Rust runtime (toolchain, vendored crates, warm cache) for a key + seed")
    s.add_argument("--seed", required=True)
    s.add_argument("--exam")
    s.add_argument("--floor", default=os.environ.get("JH_FLOOR_ROOT", "/data/floor"))
    s.add_argument("--no-warm", action="store_true")
    g = sub.add_parser("gate", help="one code-gate run on a library dir, in the night's sandbox")
    g.add_argument("--lib", required=True)
    g.add_argument("--logs", required=True)
    g.add_argument("--out", required=True)
    g.add_argument("--exam")
    g.add_argument("--floor", default=os.environ.get("JH_FLOOR_ROOT", "/data/floor"))
    g.add_argument("--install", action="store_true", help="on a pass, install the artifact + build.json into --lib")
    g.add_argument("--base", help="the input library: the lab's crates (key lab_crates) must be unchanged from it")
    a = ap.parse_args(argv)
    from night import sandbox as SB
    key = _exam_key(a.exam)
    floor = Path(a.floor)
    rt = SB.stage_runtime(SB.RuntimeSources.from_settings(None), root=floor / "rt", log=print)
    if a.cmd == "stage":
        t0 = time.time()
        warm = None if a.no_warm else warm_with(rt, floor / "rt" / ".jl-warm", log=print)
        out = stage_runtime(key, Path(a.seed), floor / "rt", log=print, warm_runner=warm)
        print(json.dumps({"runtime": str(out), "key": key, "s": round(time.time() - t0, 1)}))
        return 0
    rust_rt = stage_runtime(key, Path(a.lib), floor / "rt", log=print, warm_runner=None)
    out = Path(a.out)
    logs = out / "logs"
    pristine_logs(Path(a.logs), logs)
    if not (out / "cache").exists():
        prepare_cache(out / "cache", rust_rt / "warm" if (rust_rt / "warm").is_dir() else None)
    box = bwrap_box(rt, rust_rt, out, logs)
    box.hand_over(out / "cache")
    res = run_gate(Path(a.lib), box, key, base=Path(a.base) if a.base else None)
    if res["ok"] and a.install:
        res["manifest"] = install_artifact(Path(a.lib), res, key)
    (out / "gate.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: res.get(k) for k in ("ok", "failed", "text", "steps", "wall_s")}, indent=1, default=str))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
