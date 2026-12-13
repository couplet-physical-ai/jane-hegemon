# Prebuilt MuJoCo station (Orb output)

`orb/lab-p4a/build/{mujoco/**, ir.json}` and `orb/lab-props/build/mujoco/**` are the Orb build of the P4a station that
the MuJoCo lanes run (`stage/mjlanes.py` on CPU boxes, `stage/locallanes.py` on one machine). They are committed so a
fresh clone runs the MuJoCo twin without the Orb toolchain. Do not edit them by hand: rebuild with
`sim/mujoco/build.sh` (any Orb >= 0.9.1) and update the pins.

| build | scene sha256 (`sim.mujoco.model.scene_digest`: scene.xml + every file in assets/) |
|---|---|
| `orb/lab-p4a/build/mujoco/scene.xml` | `4ef1f048297e1a88fb822ae4eee624bf374ff874404518f6aa472d80989596dc` |
| `orb/lab-props/build/mujoco/scene.xml` | `94f5e279c1e4d2f3b902be317d02bbae9e7020a20f6f99ee5bbcea004bc2184a` |

The station's hash is the scene of the Jane-stack parity gate (`sim/parity/jane/GATE-n20.md`). Both pins live in
`sim/mujoco/scene.sha256`; `sim/tests/test_scene_lock.py` and `scripts/demo.py` check them. `JH_MJ_SCENE` /
`JH_MJ_PROPS_SCENE` point the model at another build (a run's rows then carry that build's hash).

`ir.json` is `orb ir orb/lab-p4a` (the PhysX materials and contact model `sim/mujoco/model.py` reads); its `root` and
`includes` are repo-relative paths. The robot geometry embedded in the scene carries the per-part licences of
`orb/anvil-openyam/meshes/openyam/` (MuJoCo Menagerie i2rt_yam, MIT; Anvil Robotics anvil-gripper-hw,
CERN-OHL-S-2.0): see `NOTICE` and `REUSE.toml`.
