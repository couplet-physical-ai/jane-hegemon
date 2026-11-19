"""mj-rehearse scratch: inventory of lineage-2/3 night rehearsals (Isaac side) and their libraries on disk."""
import glob
import hashlib
import json
import os
import sys
from pathlib import Path

RUNS = Path("/data/jane-hegemon/runs")
OUT = Path("/data/jane-hegemon/mjpar")


def files_sha(d: Path) -> str:
    d = Path(d)
    h = hashlib.sha256()
    for p in sorted(x for x in d.rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        h.update(str(p.relative_to(d)).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()[:8]


def lib_index() -> dict:
    """sha8 -> [dirs] for every library package dir {library/r*.py} found on /data."""
    cache = OUT / "libindex.json"
    if cache.exists() and "--reindex" not in sys.argv:
        return json.loads(cache.read_text())
    idx: dict = {}
    roots = ["/data/jane-hegemon/libs", "/data/jane-hegemon/runs/lineage-2", "/data/jane-hegemon/runs/lineage-3",
             "/data/floor", "/data/jane-hegemon/night", "/data/jane-hegemon/stage"]
    seen = set()
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            # skip shift dirs (huge)
            if "/shifts/" in dirpath + "/" or dirpath.endswith("/shifts") or "/sessions" in dirpath:
                dirnames[:] = []
                continue
            if os.path.basename(dirpath) == "library" and any(f.startswith("r") and f.endswith(".py") for f in filenames):
                pkg = os.path.dirname(dirpath)
                rp = os.path.realpath(pkg)
                if rp in seen:
                    continue
                seen.add(rp)
                try:
                    s = files_sha(Path(pkg))
                except Exception as e:  # noqa: BLE001
                    print("skip", pkg, e, file=sys.stderr)
                    continue
                idx.setdefault(s, []).append(pkg)
    cache.write_text(json.dumps(idx, indent=1))
    return idx


def main():
    idx = lib_index()
    inv = []
    for ln in (2, 3):
        for rd in sorted((RUNS / f"lineage-{ln}" / "rounds").iterdir()):
            nj = rd / "night" / "night.json"
            if not nj.exists():
                continue
            night = json.loads(nj.read_text())
            base_round = rd.name.split(".n")[0]
            arms_dir = RUNS / f"lineage-{ln}" / "rounds" / base_round / "arms"
            shifts_dir = RUNS / f"lineage-{ln}" / "rounds" / base_round / "shifts"
            for r in night.get("rehearsals") or []:
                rec = {"lineage": ln, "round": rd.name, "n": r.get("n"), "status": r.get("status"),
                       "orders": r.get("orders"), "sha": r.get("sha"), "wins": r.get("wins"), "losses": r.get("losses"),
                       "paired": r.get("paired"), "fpw": r.get("first_pass_wins"), "fpl": r.get("first_pass_losses"),
                       "reran": r.get("reran"), "cutoff": r.get("cutoff"), "error": r.get("error")}
                inv.append(rec)
            # night-level
            inv.append({"lineage": ln, "round": rd.name, "night": True, "shipped": night.get("shipped"),
                        "ship_reason": night.get("ship_reason"), "rule": night.get("rule"),
                        "library_in": night.get("library_in"), "library_sha_in": night.get("library_sha_in")})
    (OUT / "inventory.json").write_text(json.dumps(inv, indent=1))
    for r in inv:
        print(json.dumps(r)[:400])


if __name__ == "__main__":
    main()
