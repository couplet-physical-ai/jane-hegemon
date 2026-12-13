#!/usr/bin/env bash
# Build the P4a station from OrbLang: MJCF (MuJoCo), USD (geometry/mass parity vs the Isaac lab), and the IR the
# MuJoCo model reads its PhysX materials and contact model from.
#
#   ORB=/path/to/orb sim/mujoco/build.sh        (ORB defaults to `orb` on PATH; any Orb >= 0.9.1, PR #33 mimic joints)
#
# Writes orb/lab-p4a/build/{mujoco/scene.xml, usd/scene.usda, ir.json} and orb/lab-props/build/mujoco/scene.xml
# (git-ignored; rows carry the scene sha256).
set -euo pipefail
cd "$(dirname "$0")/../.."
ORB=${ORB:-orb}
P=orb/lab-p4a
timeout 300 "$ORB" validate "$P"
timeout 600 "$ORB" apply "$P" --seam mujoco --seam usd
timeout 300 "$ORB" ir "$P" > "$P/build/ir.json"
# the per-episode lab props (chaos distractors), attached to the model at build when an episode asks for them
timeout 300 "$ORB" validate orb/lab-props
timeout 600 "$ORB" apply orb/lab-props --seam mujoco
python3 - "$P" <<'EOF'
import hashlib, json, sys
from pathlib import Path
p = Path(sys.argv[1]) / "build"
x = p / "mujoco" / "scene.xml"
h = hashlib.sha256(x.read_bytes())
for f in sorted((x.parent / "assets").glob("*")):
    h.update(f.name.encode()); h.update(f.read_bytes())
print(json.dumps({"scene_xml": str(x), "scene_sha256": h.hexdigest(), "usd": str(p / "usd" / "scene.usda"), "ir": str(p / "ir.json")}))
EOF
