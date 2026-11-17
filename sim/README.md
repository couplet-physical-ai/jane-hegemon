# sim/: MuJoCo as a second sim backend (D24)

The bulk of the work that needs no camera images runs in MuJoCo (CPU, many lanes per box); anything a policy, Jane,
Jev or a judge sees through an RGB camera stays on Isaac. One source of truth for the station: OrbLang (`orb/`).
Gates and scores compare only within one backend; the backend is part of the cell id (`P4a/<cond>/<profile>@mujoco`)
and of the exam digest (the scene sha256).

```
orb/anvil-openyam/          the bimanual OpenYAM bench (Orb Cloud shared orb, revision 7, vendored; never re-authored)
orb/lab-p4a/station.orb     the P4a station: composition, cart, MuJoCo contact model (rolling / torsional / restitution)
orb/lab-p4a/station.gen.orb generated from the Isaac lab tree by tools/lab2orb.py (sizes, poses, masses, PhysX materials)
sim/mujoco/model.py         MJCF (from Orb) -> MjModel: episode DR / chaos placements, PhysX friction combine, gravcomp
sim/mujoco/backend.py       MuJoCoBackend = openyam_bench's server Backend (no limits; depth-only cameras)
sim/mujoco/serve.py         the unchanged openyam_bench BenchServer around it, in-process (+ machine.list etc.)
sim/mujoco/episode.py       one episode = learning.eval.episode.run (unchanged) on MuJoCo -> result.json
sim/mujoco/batch.py         CPU lanes over a plan (learning.eval.batch's run-dir layout)
sim/mujoco/routing.py       per-condition needs / port status / parity -> backend
sim/parity/                 the parity gate: GATE.md (pre-registered), plan.py, compare.py, geometry.py, results/
sim/tests/                  unittest (stdlib parts in CI; MuJoCo parts skip without mujoco / the Orb build)
sim/tools/                  debug: smoke_backend.py, debug_perceive.py, debug_view.py (RGB only with JH_MUJOCO_DEBUG_RGB=1)
```

## Build (Orb)

Orb >= 0.9.1 (Exowatt-ExoDyne/orb, PR #33 mimic joints). Either the packaged CLI (Orb README "Install": brew cask
or the curl installer) or a venv from a checkout (venv and caches on a big disk, never the devbox root):

```bash
GIT_TERMINAL_PROMPT=0 git clone https://github.com/Exowatt-ExoDyne/orb /data/$USER/orb
uv venv /data/$USER/orb-venv && uv pip install --python /data/$USER/orb-venv/bin/python -e '/data/$USER/orb[export,capture]'
```

Build the station (MJCF + USD + IR; ~1 min, git-ignored output, prints the scene sha256):

```bash
ORB=/data/$USER/orb-venv/bin/orb sim/mujoco/build.sh
#   = orb validate orb/lab-p4a
#     orb apply orb/lab-p4a --seam mujoco --seam usd   -> orb/lab-p4a/build/{mujoco/scene.xml,usd/scene.usda}
#     orb ir orb/lab-p4a > orb/lab-p4a/build/ir.json   (PhysX materials + contact model the loader reads)
```

Regenerate the station from the Isaac lab tree (only when the lab's stage changes; needs usd-core):

```bash
python orb/lab-p4a/tools/lab2orb.py --lab ~/jh/lab/cb81121 --out orb/lab-p4a     # station.gen.orb + meshes/
```

Geometry / mass parity of the Orb USD vs the current Isaac lab stage (for a later switch of Isaac to the Orb USD;
Isaac's lab stays on the lab tree for lineage 1):

```bash
python -m sim.parity.geometry --lab ~/jh/lab/cb81121 -o geometry.json
```

Result at 41630ab: **PASS**, every station object (bench, dish, ball, boat, power unit, disc, fittings, bracket, both
arm bases) 0.0 mm / 0.0 deg, masses equal, collision extents within 0.01 mm; the MuJoCo arm links at home 20/20 equal
to the lab's (0.0 mm).

## Environment

A venv with `mujoco>=3.3` (4.0.1 used), numpy, scipy, usd-core, msgpack, websockets, pyyaml, pillow,
opencv-python-headless, trimesh, PyOpenGL; and the lab tree on PYTHONPATH (the routine, learning.eval, openyam_bench):

```bash
L=~/jh/lab/cb81121
export PYTHONPATH=$PWD:$L:$L/robots/vendor/openyam-bench:$L/robots
export MUJOCO_GL=egl          # GPU box; CPU box: MUJOCO_GL=osmesa PYOPENGL_PLATFORM=osmesa (apt-get -y install libosmesa6)
```

Never run lanes, sweeps or builds on devbox-farce (AGENTS.md); use a CPU fleet box:
`python3 -m fleet up --class cpu --campaign <c> --lanes 32 --hours 4 --max-usd 10 --approve` (c7i/c7a, 2 vCPU per lane).

## Run

One episode (spec = a learning.eval episode spec + `out`):

```bash
echo '{"task":"P4a","policy":"scripted","seed":962000,"chaos":{"name":"nudge_ball","params":null},"out":"runs/x/s962000"}' > spec.json
python -m sim.mujoco.episode --spec spec.json        # -> runs/x/s962000/{result.json,trace.json,episode.log}
```

`result.json` = every learning.eval field (valid, success, success_referee, success_referee_strict, failure_mode,
station_drift_mm, wall_s, sim_s, policy_end_s, hook_results, gt, setup, chaos_plan, ...) plus `backend: "mujoco"`,
`route`, `needs`, `t_end`, `mujoco{version, scene_sha256, contact_model, applied, stats}`. Hooks (`spec.hooks`, the
`episode.load_hooks` interface) run unchanged; a hook that asks for RGB frames gets `Unsupported`.

Batch (CPU lanes, resumable, one bounded process group per episode):

```bash
python -m sim.parity.plan --conditions nominal nudge_ball --seeds 962000:962020 -o plan.json
python -m sim.mujoco.batch --plan plan.json --out runs/b1 --lanes 16 --episode-timeout 1200
#   runs/b1/P4a/<cond>/scripted/s<seed>/{spec.in.json,result.json,trace.json,episode.log}, rows.jsonl, status.json, summary.json
```

## Physics and perception decisions

- **Station:** the Isaac lab's own numbers (lab2orb.py): sizes, poses, masses, inertias, PhysX static / dynamic
  friction and restitution with their combine modes (reproduced through MuJoCo geom priority: pads > ball >
  boat / dish / clutter > the rest). The faceted PhysX ball hull is a sphere with rolling resistance r x tip_tan =
  2.6 mm and torsional friction (eden sim2sim: strict differed without it).
- **Solver:** dt 1/480 s (2 substeps per 240 Hz server tick), implicitfast, Newton, elliptic cone, stiff contacts
  (solref 2 dt; the finger pads 4 ms), gravity compensation on the arm links (Isaac: disable_gravity on the links).
- **Arms:** openyam_bench's description (joint names, Anvil gains kp/kd, armature, the gripper law with its effort
  feed-forward). Position + velocity targets like the Isaac drive. **No limits:** no joint range, ctrlrange,
  forcerange or velocity limit anywhere (tests enforce it on the .orb sources and the compiled MJCF/USD).
- **Cameras: depth only.** The routine perceives with depth from its own cameras (top, wrist_l, wrist_r) at the
  description's optical frames; `read_camera(depth=False)` raises `Unsupported`. Only visual geoms are rendered
  (never sites: the affordance frames look like balls in a depth image).
- **Depth vs state (measured, decision: depth).** A successful MuJoCo P4a episode (p50 over the 60 rows of run
  `mjc-r2b`) takes 83 s wall for 12.4 s sim: physics 0.75 s, 11 depth renders 0.29 s (26 ms each on llvmpipe,
  8-15 ms on EGL), the rest is the routine itself (py-spy: IK in `Transfer.choose_arm` / `ik_any` ~72 %,
  perception ~14 %). A `state` mode (ground-truth poses instead of depth) would save < 1 % of wall, change the
  robot's own perception (it must stay unchanged) and hide the perception outcomes the gate compares (e.g.
  `different_ball` fails at perception on both backends). Depth it is.

## Routing (P4a)

`python -m sim.mujoco.routing` prints the live table (it reads `sim/parity/results/`). `rgb` -> Isaac always; MuJoCo
only when ported AND the condition passed the parity gate.

ROUTING_TABLE

## Parity gate

Rule (pre-registered, `sim/parity/GATE.md`): over n >= 20 paired valid seeds of 962000-962999, paired agreement on
`success_referee` >= 0.85 and |success diff| <= 0.10. Run both sides on the same plan, then compare:

```bash
python -m sim.parity.plan --conditions nominal nudge_ball nudge_boat friction_low --seeds 962000:962020 -o plan.json
python -m learning.eval.batch --plan plan.json --out RUN_I --lanes 4 --port0 8920      # Isaac (lab tree, GPU box)
python -m sim.mujoco.batch --plan plan.json --out RUN_M --lanes 16                     # MuJoCo (CPU box)
python -m sim.parity.compare --isaac RUN_I --mujoco RUN_M --write sim/parity/results --md sim/parity/RESULTS.md
```

Current numbers: `sim/parity/RESULTS.md`.

## Tests

```bash
python -m unittest discover -s sim/tests -t .
```

CI (`.woodpecker/ci.yaml`, step `sim-tests`, stdlib image): routing and the no-limits guard on every `.orb` robot
source. The model / backend cases (no limits in the compiled model, DR placements survive reset, joints hold home,
depth renders, RGB refused, the boat's ball sites) need mujoco, the Orb build and the lab tree: run them on a parity
box after `sim/mujoco/build.sh` (they skip cleanly elsewhere).
