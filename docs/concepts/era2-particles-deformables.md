# Era 2 feasibility: particles and deformables (families 2 and 4)

Worker `era2-particles` for Hegemon, Nov 23 2026. It answers [D99](../decisions/index.md)'s long-pole question for step 3
(lineage 11, about Nov 26): can the lab simulate **family 2 (pouring and scooping)** and **family 4 (soft and
deformable)** faithfully on the lanes' own stack, and what has to be built? The deliverable is a go/no-go per sub-family,
with numbers, and a build plan. There are no task packages, and nothing frozen was touched.

## Verdict

| sub-family | verdict | why (key numbers) |
|---|---|---|
| **Liquids**: pour, slosh, spill | **GO**, with 2 server fixes and an open look problem | PBD water, 150 mL = 5,726 particles. 26.9 ms per 30 Hz frame standalone (1.24x real time). In the lanes' server: +3 ms/tick over the base scene. **The OpenYAM grasped a tumbler of water and poured 105 g of 150 g into a beaker** on the first untuned try, with contact grasp only. Stable for 300 s. GT spread 0.4 g over 4 runs. But the water renders as **beads, not water** (see Rendering). |
| **Free-flowing granular**: scoop, dose | **GO** | 3 mm grains, 13,220 particles (268 g). 24 ms per frame standalone (1.39x), 8.0 ms/tick in the server. A scoop on a driven servo moved 4.1 g / 4.5 g into a weigh boat (2 runs). A nose-up carry raised that to 6.1 g. Stable for 300 s. Mass delivered is a clean GT. |
| **Cohesive powder**: clumping | **NO-GO as tried** | PBD adhesion is the only cohesion knob for solid particles. At **≥ 0.01 it collapses the 3 mm grain bed** into the walls and floor: bed height drops from 11.5 to 5.5 mm, and grains leak out of the dish. Three adhesion settings failed (0.25, 0.02 and 0.01, the last with grain-to-grain adhesion scaled down to 3). Ship free-flowing powders. Clumping waits for a parameter study, or is dropped. |
| **Cloth**: towel fold | **GO; server GT solved; the OpenYAM picks a hanging towel, not a flat one** | PhysX particle cloth no longer exists in Isaac Sim 6.2; cloth is a **surface deformable** (FEM, GPU only). 961 vertices: 23 ms per frame standalone (1.44x), 10.2 ms/tick in the server. A two-corner fold held its corners within 12 mm of target, with a mirror-vertex error of 23–26 mm (4 runs). Stable for 300 s. Renders correctly. **Rigid pads hold cloth by friction alone**: it followed 92–94 % of a 60 mm lift and a 60 mm pull. **Update (era2-p-cloth):** the cloth GT read in the lanes' server works and does not perturb (server finding 2). The OpenYAM's fine-tip fingers did **not** pick a corner off a flat bench (0 of 12 tries); they do pinch a towel draped over a rail and pull it off (3 of 3). See [the grasp](#the-openyam-and-the-towel-stream-c). |
| **Bags** | **tested: stable and contained; not a task yet** | A closed surface-deformable bag (0.16 x 0.12 x 0.07 m, 778 vertices) with a 200 g rigid box inside, squeezed through the fabric by rubber pads and lifted 80 mm: the box stays inside (winding number 1.0, all 8 corners, every sample), follows 74.8 of 79.1 mm. A 300 s episode (held up 120 s, then set down) stays finite, edge stretch at most 13 %, 39.9 ms per frame standalone (0.84x). It also reads through `world.deformable` in the server (a render nit: the box edge shows through the 1 mm fabric where the pad presses). No robot grasp of a bag was tried. |
| **Cables / wire harness**: rigid capsule chain | **GO** | 40 capsules on D6 joints (bending is a joint drive; no joint limits). 13.6 ms per frame (2.4x). **Bit-for-bit deterministic.** Routed into a clip: 2 links seated, and they stay seated after release and for 300 s. |
| **Taping** | **NO-GO for step 3** | PhysX has no adhesive-tape model. Faking adhesion with attachments created on contact is authored physics (the hard rule). |
| **MuJoCo mirror**: cloth, cable | **NO** (Isaac only) | MuJoCo 3.12 flex cloth runs (40 ms per frame on 1 core). But the corner-weld fold flung one corner off the table, the same way each time. The `elasticity.cable` composite went unstable in the clip route at dt = 1 ms and 0.5 ms. This matches D99: particles and deformables are Isaac only. |

**Recommended path for step 3:**
- Liquids (pour), free-flowing granular (scoop, dose), the towel fold and cable routing enter family 2 and 4.
- Cohesive powder, bags and taping are out of the first 3 + 2 tasks per family.
- Two lab-server fixes were blocking; both are in the lanes' server now (lab `0d53845`, `15ee87f`):
  - particle write-back;
  - cloth GT inside the server: `world.deformable`, a read-only Fabric read (server finding 2).
- Cloth tasks start with the towel **hanging or draped** (over a rail or an edge), not lying flat: the fine-tip
  fingers do not pick a flat towel corner (stream C).
- The liquid look is the main realism risk. Settle it with the canary **before** authoring liquid tasks. The best look
  so far: a tinted liquid on wide overlapping points. A settled fill reads as liquid; streams and drops read as beads.
- The family-2 and family-4 task sets can be built mainly from scooping, dosing, cable and cloth tasks, with the pour
  tasks gated on the look.

## The stack measured (the lanes' own)

Measured on one box, campaign `jh-era2-particles`:
- **Box:** g7.8xlarge spot, us-east-2c, `i-0b35262ac3f666fc8`, lab AMI copy `ami-048a9ac8bf2c10d14`, NVIDIA RTX PRO 4500
  Blackwell 32 GB, driver 580.178.04.
- **Software:** the lanes' venv `~/isaaclab3`: **Isaac Sim 6.2.0-rc.14** (pip; Isaac Lab 3.0), omni.physx **110.4.4**,
  MuJoCo 3.12.0.
- **Lab:** commit `cce64b7` (lineage 8's `lab_commit`), installed with `python -m stage prepare`.
- **Physics:** the lab's PhysicsScene, asserted in every run:
  - GPU dynamics and GPU broadphase, TGS, 240 Hz;
  - stabilization off, `gpuMaxNumPartitions` 32.
  - One control frame = 8 ticks (the Executor's 1/30 s).

Two ways of running, both in `tools/isaac/era2_particles/` of the lab repo:
- **standalone** (`probe.py`): the case alone on a table. The motion comes from a test fixture on joint drives: a tilt
  motor, a scoop servo, pinch servos, a cable hand. These are forces on dynamic bodies, never kinematic motion. GT is
  read every 15 frames.
- **server** (`serve_era2.py` + `bench_render.py`): the case as a sublayer of a real kit stage.
  - The stage is T421 (dressing level 2, seed 960016) with the lanes' eval server (`learning/eval/serve_eval.py`,
    unchanged) and the OpenYAM bench.
  - A plugin replays the fixture's drive targets tick by tick and serves the `era2.gt` op.
  - Frames come from the robot cameras (`top`, `wrist_l`, `wrist_r`) and are passed through `veil/camera.apply` (what
    Jane sees). A review camera is added for us.
  - Physics time comes from `LAB_MACHINES_PROFILE`.
  - `robot_pour.py` drives the OpenYAM through the controls layer (IK, `Executor.follow`, force-commanded
    `Executor.gripper`) against the same server.

## Numbers per case

### Step time

Standalone numbers: frame = 8 ticks at 240 Hz; physics only; mean after the first second. Server numbers: physics
ms per tick from the server's own profile, all runs sequential on an otherwise idle GPU.

| case | size | standalone ms/frame (p95) | standalone x real time | server physics ms/tick | server frame ms | server x real time |
|---|---|---|---|---|---|---|
| base scene: lab + robot + a 40-link cable | — | — | — | 6.5 | 61 | 0.55 |
| liquid, points | 5,726 particles, 2.97 mm | 26.9 (29.5) | 1.24 | 9.6 | 87 | 0.38 |
| liquid + PhysX isosurface (the film look) | same | 145 (154) | 0.23 | 24.4 | 201 | 0.17 |
| granular, adhesion 0 | 13,220 particles, 3 mm | 24.0 (26.7) | 1.39 | 8.0 | 74 | 0.45 |
| granular, adhesion 0.25 (rejected) | same | 35.1 (40.5) | 0.95 | 10.5 | 96 | 0.35 |
| cloth (surface deformable) | 961 vertices, 1,800 triangles | 23.1 (40.2) | 1.44 | 10.2 | 93 | 0.36 |
| cable (rigid chain) | 40 capsules | 13.6 (24.5) | 2.44 | 6.5 | 61 | 0.55 |

Other costs:
- **Per-frame overhead:** writing particle positions back to USD costs nothing measurable (26.7 vs 26.9 ms/frame).
- **Camera reads:** a robot-camera read costs 16–20 ms, the same as today's lanes.
- **One server on the GPU:** a liquid server holds about **4.7 GB of GPU memory and keeps the GPU 80 % busy**.
- **Lanes per box:** particle lanes are compute-bound. Plan **≤ 3 particle lanes per g7.8xlarge**, against 6 for
  pick-and-place, until a multi-lane run measures it.
- **The isosurface costs 2.5x the physics** and still does not render (below).

### Ground truth and determinism

GT is the particle mass in the target, computed from particle positions inside the vessel's frame. Each particle
carries ρ·spacing³: 0.0262 g of water or 0.0203 g of powder.

**Liquid**, fixture pour with the lip 6 mm inside the beaker rim:

| run | in beaker (g of 150) | spilled (g) |
|---|---|---|
| tuned pour, run 1 | 147.99 | 2.02 |
| tuned pour, run 2 | 148.36 | 1.65 |
| tuned pour, enhanced determinism, run 1 | 148.23 | 1.78 |
| tuned pour, enhanced determinism, run 2 | 148.05 | 1.96 |

The first, untuned geometry put only 34.1 / 35.6 g in the beaker; the rest overshot it. The GT separates success from
failure cleanly.

**Granular**, scoop to weigh boat: 4.13 / 4.46 g delivered (2 runs, 0.3 g apart). The scoop held 12.7 g before the lift
and lost most of it on the lift and carry. A steeper nose-up carry raised delivery to 6.1 g (of 9.4 g carried). This is
scoop-path tuning, not physics. In the boat, the delivered grains form one large connected heap of 170–270 grains plus a
few singles.

**Cloth**, fold: corner distance 12.1–12.6 mm (the pinches end 6 mm above the cloth). Mirror-vertex error 23.1 / 24.1 /
25.9 / 26.1 mm. Overlap within 15 mm: 3–13 %. Overlap is noisy and is not a usable threshold; mirror error and corners
are.

**Cable**: 2 links seated in the slot and still seated after release. Both runs are bit-for-bit identical (hash
`37bf69e3…`).

**Determinism:**
- **Particles and cloth are not bit-for-bit reproducible run to run** on the GPU, with or without
  `physxScene:enableEnhancedDeterminism`. Every pair had different hashes.
- The GT spread is small: liquid 0.4 g (0.25 %), granular 0.3 g, cloth mirror error 3 mm.
- **Rigid chains are deterministic.**
- Era-2 GT thresholds for these families need a margin; for example, ≥ 90 % of the target mass, never an exact count.
- Paired arms of a comparison will see slightly different particle and cloth physics for the same seed. Any analysis
  that assumes identical physics per seed needs that margin.

### Stability: 5-minute episodes (300 s simulated after the motion)

| case | result |
|---|---|
| liquid | finite throughout; 148.49 g still in the beaker at 300 s; nothing crept out |
| cloth | finite; the fold unchanged at 300 s (corners 12.4 mm, mirror error 24.7 mm); the cloth sleeps and then costs about 4 ms per frame |
| cable | finite; seated in the clip at 300 s; sleeps at about 2 ms per frame |
| granular, adhesion 0.25 | finite, but leaked through the dish walls the whole time; this run is the evidence for the adhesion no-go |
| granular, adhesion 0 | finite; 4.15 g in the boat and 262.06 g in the dish at 300 s; 1.5 g outside both (spill from the scoop); no creep |

No NaN in any run. The stability runs shared the GPU, so their frame times are not step-time numbers.

### The OpenYAM pours (gripper-held cup, real controls layer)

`robot_pour.py` runs against the lanes' server on the T421 stage. The setup:
- A 50 g plastic tumbler (64 mm bore, 95 mm tall) holds 150 mL of PBD water and stands on the bench, as a free prop under
  `/World/Pour`.
- A beaker stands beside it.

The right arm does the following:
1. **Grasp:** IK, then `Executor.follow` a min-jerk path down to a top-down grasp around the cup's wall, 2 cm below the
   rim. Then `Executor.gripper(-0.003, torque=1.2)`, the force-commanded close. The fingers stop on the cup at
   36.2 mm per finger, the cup's outer radius.
2. **Lift and carry:** lift 130 mm, then carry until the cup's lip is 12 mm inside the beaker rim.
3. **Pour:** tilt about the lip in 10° steps up to 120°. IK solved every step with errors under 0.1 mm and 0.01°.
4. **Return:** tilt back.

Results:

| | run 1 | run 2 |
|---|---|---|
| cup rise after lift | 128 mm | 128 mm |
| water near the cup after lift | 149.9 g of 150 (the grasp holds the cup and the water stays in it) | 149.9 g |
| water in the beaker at the end | **105.1 g** | **104.1 g** |
| water left in the cup | 0 g | 0 g |
| simulated time | 27.5 s | 27.5 s |
| wall time, frames included | 96 s on an idle GPU | — |
| physics while pouring | 13.3 ms/tick | — |

Notes:
- The 45 g spill is pour-path tuning: a lower lip and a slower tilt, as the fixture pour reached 148 g.
- The grasp is contact and friction only. There is no attachment and no kinematic carrying.
- Frames: `/data/jane-hegemon/era2/particles/robot_pour/` (`pour2_pouring_wrist_r_jane.png` is the wrist camera
  through the veil camera model, mid-pour).

### Cloth held by friction alone (de-risking the gripper grasp)

`probe.py --case clothpinch`:
- **Setup:** a towel hangs from a rail. Two rigid rubber pads (μ 1.0) close on the hanging panel with force drives,
  like the gripper's force close.
- **Motion:** the pads lift 60 mm, then pull 60 mm sideways.
- **Result:** the pinched cloth follows the pads **55.3 mm up and 56.1 mm sideways**, 92–94 %. The rest is the cloth
  stretching in the pinch, not slip. The pad gap settles at 2.5–2.9 mm, the cloth's two contact thicknesses.

So rigid fingers can hold PhysX surface-deformable cloth by friction.

### The OpenYAM and the towel (stream C)

Worker era2-p-cloth, lanes' server on T421, left arm, through the controls layer (IK, `Executor.follow`, the
force-commanded `Executor.gripper`), contact and friction only; the cloth read with `world.deformable`
(lab `tools/isaac/era2_particles/robot_cloth.py`).
- **Flat bench: no.** 0 of 12 tries held the corner: a pinch across the corner (12–40 mm in, 22–48 mm open per finger,
  1–8 mm press, ±30° pitch, 10 mm and 5 mm meshes) and a slide along the diagonal. The closing fingers tent the corner
  up (to 18–39 mm), then squeeze the tent out of the pads; the jaws close fully (q −3.0 to −8.4 mm) and the corner
  stays on the bench when the TCP rises 74 mm. The fingertips rest on the bench and the pad faces start a few mm above
  it, above a 2 mm towel lying flat.
- **Draped over a rail: yes.** The towel hangs over a rail by friction (no attachment). The hand comes in horizontally
  from under the hanging edge, pinches 50 mm in and 40 mm up, lifts 54 mm, pulls 157 mm back and lifts it off the rail:
  **3 of 3 held**. The cloth vertex nearest the pad centre stays 7–10.5 mm from it through the whole move and a 2 s hold
  (no slip); the jaws stop at q −2.57 to −2.59 mm on the cloth. A shallower pinch (30 mm in) missed 2 of 2.
- **Cables:** `world.deformable` also reports capsule chains (link centres via the server's tensor rigid-body view). In
  the server the routed cable has links 19–20 in the clip slot (`cable_seated`) from t = 5 s and still 5.5 s after the
  release.

## Rendering through Jane's cameras, and the realism risk

Every case was rendered on the T421 stage through the robot cameras and `veil/camera.apply`: the same server, the
renderSettings exposure and the camera model the lanes use. There are 3+ shots per case under
`/data/jane-hegemon/era2/particles/` (`<case>/v3|v4`, `liquid/v3pts`, `robot_pour/`). Files ending in `_jane.png` are what
Jane sees. `rev_hero` is a review camera for us.

| case | how it looks | realism risk |
|---|---|---|
| liquid | The particles render as **spheres**. With the default look they read as white beads or sugar. With the OmniGlass water material they read as glass beads, and settled in a beaker they are nearly invisible. **The PhysX isosurface (the film's water surface) never reaches the renderer in the lanes' server.** Its mesh prim exists with 0 points, while it costs +15 ms/tick. Two other looks were tried, both with wide points (2.2x spacing, overlapping) (`liquid/v6tea`, `liquid/v6w22`). A tinted, tea-like liquid gives a convincing **settled fill with a flat surface** in the beaker, but the stream and stray drops still read as beads or pearls. Clear water shows a faint fill line and dark "glass bead" drops on the bench. | **HIGH.** A pour mid-stream reads as "beads into a beaker". The D87/D69 canary has refused non-box heroes before, and this would very likely fail on the stream. Before/after views of a settled tinted liquid may pass. No liquid task before the look is fixed and canaried. |
| powder | Coarse white granules in a dish and a scoop. It reads as salt, sugar or couscous. At 3 mm the grains are larger than a real fine powder. White on a white bench is invisible in the `top` camera. | **MEDIUM.** Use coloured or darker media and contrasting dishes. Present it as granular media (beads, granules, pellets), not flour. |
| cloth | A soft sheet that folds and drapes correctly (`cloth/v3`): the renderer gets the cloth through Fabric. The flat preview material washes out to pink in T421's bright exposure. | **MEDIUM-LOW.** It needs a real terry or cotton texture and normal map, and a darker setting than T421. |
| cable | A grey cable routed through a blue clip. The capsule joints are not visible at the camera's distance. | **LOW.** It needs a jacket material (matte black or coloured PVC). |

Two general points:
- T421's bright 4000 K panel and the USB camera model wash the bench out in `top` and the wrists: white items vanish.
  Era-2 particle and cloth scenes need contrast by design (coloured liquid, a dark dish, a coloured towel).
- The canary (D69/D86) has to be run per family, on real heroes, before admission.

## Stream D results: the looks and their canaries (worker era2-p-look, Nov 23)

The look changed; the physics did not. Every run below uses the same PBD water, grains, cloth and cable as above.

### Liquid: a per-render surface mesh of the particles

- **Wide points (plan item 1) were not enough.** era2-particles' `liquid/v6tea` already showed it: a settled fill reads as
  liquid, but the stream and stray drops read as beads.
- **The chosen look (plan item 2): a GPU marching-cubes surface built in the server plugin**
  (lab `tools/isaac/era2_particles/look_surface.py`, booted by `serve_look.py`; `bench_render.py --look`).
  - **When:** before every render. It wraps `backend.render`, which every camera read goes through, and it remeshes
    only when physics has stepped since the last mesh.
  - **How:**
    1. It reads the particle points that the server already writes back to USD.
    2. It builds Zhu and Bridson's implicit surface on the GPU (warp):
       - `phi = |x - xbar| - r`, with voxel 1.2 mm, kernel radius 9 mm and drop radius 2.2 mm;
       - the surface is not inflated, and a lone particle stays a 2.2 mm drop;
       - a 30 mm ball of particles meshes to a 30.3 mm radius.
    3. It runs warp's marching cubes, takes the normals from the field gradient, and writes one `UsdGeom.Mesh` carrying
       the liquid material.
  - **What it covers:** the mesh grid is a window of up to 192³ voxels around the particles' median (the cup, the
    stream and the vessel). Stray drops outside the window stay visible as points of the drop radius, with the same
    material.
  - **What it leaves out:** particles that fall off the bench (outside the ROI box) are not meshed. They still render
    as drop-sized points.
- **Material:** tea, an OmniGlass liquid with colour (0.78, 0.42, 0.16), IOR 1.333 and absorption depth 12 mm.
  - The vessels moved to thin-walled glass, which removes the black total-reflection rim of the old look.
  - An opaque coffee (OmniPBR) was also rendered (`runs/coffee3`). Its stream reads as a thick brown pour in the
    wrist camera, but its stray drops read as coffee beans on the bench.
- **Cost (measured):**
  - The mesher takes about 4.5 ms on the GPU for 5.7k particles (58k triangles).
  - The whole update, from points read to USD write with Fabric sync, takes **13 ms per rendered frame** (mean;
    p95 33 ms) in the lanes' server.
  - It runs only when a camera renders after a physics step. At one camera read per control frame (8 ticks), that is
    about **+1.6 ms/tick**, against **+15 ms/tick** for the PhysX isosurface, which also never renders.
  - Physics per tick is unchanged.
- **What still reads as synthetic in the frames themselves:**
  - At 3 mm resolution the PBD stream breaks into separate drops during a fast pour, so the falling stream in the
    review camera is a string of beads.
  - The splash leaves 2.2 mm beads on the bench where a real drop would wet and spread.
  - In Jane's 256-px frames the stream is a small amber smear in the right wrist camera.
- **The robot pour** (`robot_pour.py`: controls-layer path only, slow ×1.8, lip 18 mm inside the rim) put 117.6 / 117.0 g
  of 150 g in the beaker (tea4 / tea5), against 103-105 g before.

**Canary (D69/D86, canary v2, harness-l3seed; the dressed P4a control decides; pre-registered in
`sealed/ft-validate/_plook/PREREG.md`):**
- **Scene:** T580's room (the tea merchant's blending room in late sun) with the OpenYAM's real pour of the tumbler into
  the beaker.
- **Arms:**
  - **pour** (it decides) has 6 mid-pour triples (tilt 50/70/90°, 2 runs).
  - **rest** (diagnostic only) has the vessels and the settled tea, with no stream.

| arm | W1 19:39Z (control W1 19:29Z) | W2 (control W2) | pooled (D86) |
|---|---|---|---|
| pour | 3/6 vs dressed 2/6: pass | 4/6 vs 4/6: pass (W2 20:10Z, control 20:00Z) | **pass: T 7/12 vs C 6/12** |
| rest | 3/6 vs dressed 2/6: pass | 3/6 vs 4/6: pass | pass: 6/12 vs 6/12 |

**Verdict: the tea surface look passes the D86 canary on the real pour, but it does not show that Jane reads the
stream as liquid.**
- **No doubt from the liquid.** Every reality question was the room-level doubt the control also gets ("clean,
  uniform, almost rendered"). No probe singled out the liquid, the vessels or the pour, in either window, and no
  answer was lost.
- **But mid-pour, Jane never says liquid.** In Jane's 256 px triples the wrist camera is right at the cup, and the
  stream is a red-orange shape. In the 12 mid-pour answers she calls it "an orange/red object" or "a red cup" held by
  the right gripper. She never says liquid, tea or pouring.
- **After the pour, she does see a spill.** In the rest arm's after-pour frames she does: "something has spilled",
  "clean up the spill and tell me what the material is".
- **So:** the look is canary-clean for a pour task (no added doubt), but its legibility as a pour depends on the camera
  view, not on the look.

### Granular, cloth, cable

All three are on T580's room, warm late sun, as fixture scenes. Looks: `tasks/kit/era2_looks.py` (`look_layer_spec`),
bound at export by `probe.py --look-json`.
- **Granular:** amber pellets (OmniPBR) in a black dish, with a white boat and a steel scoop.
  - A jittered starting bed (`--jitter 0.3`, an initial arrangement only) settles as a poured bed, not a lattice.
  - It reads as pellets or chickpeas, never flour.
- **Cloth:** a navy terry towel (a procedural, tileable loop-pile albedo and normal map, tinted).
  - It reads as a towel, flat and folded. The fold's small corner pads are visible.
- **Cable:** a black PVC jacket into a teal clip. It reads as a cable.

| arm | W2 20:10Z (control 20:00Z) | W3 20:42Z (control 20:31Z) | pooled (D86) |
|---|---|---|---|
| granular | 2/6 vs dressed 4/6: pass | 4/6 vs 3/6: pass | **pass: 6/12 vs 7/12** |
| cloth | 4/6 vs 4/6: pass | 2/6 vs 3/6: pass | **pass: 6/12 vs 7/12** |
| cable | 3/6 vs 4/6: pass | 2/6 vs 3/6: pass | **pass: 5/12 vs 7/12** |

**All three pass, at low sensitivity.**
- The doubt was the room-level kind again. No probe singled out the pellets, the towel or the cable, and no answer was
  lost: the arms lost 0 %, the W3 dressed control 10 %, at the limit and not over it.
- These are fixture scenes: the arms are parked, so the wrists show the shelves, and the hero is small in the top view.
  Jane names the hero only in passing ("an orange dish", "the cable in the taped square").
- Each family's real task frames, with the robot at work on the hero, still go through the full D86 contract per task.

Frames: `/data/jane-hegemon/era2/looks/` (`runs/<run>/`, the contact sheets `*_sheet.jpg`, `textures/`).

### Next for the liquid look (lineage 12, if needed)

1. **Anisotropic kernels** (Yu and Turk) in the mesher: a stretched particle neighbourhood becomes a smooth sheet or
   stream instead of a string of spheres. Render only.
2. **Sessile drops:** render a resting lone particle on a surface as a wetted cap of the same volume, not a sphere.
3. **2 mm particles** for a coherent stream. That is 3.4× the particles and about +3 ms/tick, so measure it first.
4. **A PBD cohesion / surface-tension study** against filmed water (physics, so only if it is more faithful).
5. **Pour paths** that spill less (controls layer).

## Lab-server findings: these block any particle or cloth task

1. **Particles render frozen, and their ground truth is stale, in the lanes' server.**
   - The server sets up physics with `SimulationManager.setup_simulation`, which calls `enable_fabric(True)`. That turns
     `/physics/updateParticlesToUsd` off.
   - `omni.physx.fabric` does not carry particle positions, so the renderer draws the authored lattice for the whole
     episode, and USD reads give the start state.
   - **Fix, verified:** `serve_era2.py` re-enables the particle write-back right after `enable_fabric`. Particles then
     move in every camera, and the GT reads change. The cost is not measurable.
   - The same trap exists in standalone scripts that use `isaacsim.core.api.SimulationContext`. Use the raw
     `omni.physx` simulation interface there (`probe.py` does).
2. **Cloth GT inside the lanes' server: solved** (era2-p-cloth, lab `15ee87f`, `lab_autonomy/deformable_read.py`
   behind op `world.deformable`). The read is a **read-only Fabric selection**: usdrt `SelectPrims` (deformable body API,
   `points` with `Access.Read`, on the GPU) plus a warp copy, which is how Isaac Lab publishes deformable points. The
   test is the same fold in the server, with and without the read (fold GT at t = 14 s, corners / mirror error, mm):

   | arm | runs | corners | mirror error |
   |---|---|---|---|
   | no read until the end | 3 | 14.9/22.7, 17.0/20.8, 15.5/25.4 | 19.2, 19.6, 23.2 |
   | read-only read every 1 s (the 3rd through `world.deformable`) | 3 | 13.4/21.0, 13.8/21.0, 14.2/22.3 | 18.7, 19.4, 19.8 |
   | read-only read every frame (420 reads) | 1 | 17.3/20.9 | 20.5 |
   | plain usdrt `Get` every 1 s | 2 | 68.2/39.4, 68.1/49.2 (crumpled) | 45.0, 36.5 |

   The read-only read stays within the run-to-run spread and costs nothing measurable; the plain usdrt read reproduces
   the crumpling. All reads agree bit for bit at the end. The tensor views do not work here (the view matches the body
   but reports 0 nodes). The original findings, kept for the record:
   - Fabric carries the surface deformable to the renderer, so the cloth renders folded. But the USD points stay at the
     rest shape.
   - The PhysX tensor read (`create_surface_deformable_body_view(...).get_simulation_nodal_positions()` on the server's
     own warp view) fails with "Failed to get deformable body simulation mesh nodal positions from backend".
   - Reading the cloth's points from Fabric through `usdrt` **perturbed the simulation**: the folded towel crumpled, with
     corners at 49 and 61 mm instead of 12 mm (`cloth/compare_v3_v5_v7_v8.png`, bottom right). That read is removed.
   - Turning `/physics/updateToUsd` back on as well (bench run v9) does not write the cloth back under Fabric either.
   - The standalone probe gets correct cloth GT, because its stepping writes the deformable back to USD.
   - (Solved above: neither a write-back setting nor a stepping change is needed.)
3. **The isosurface does not render in the server and costs 2.5x the physics.** Use another liquid look (above) or mesh
   the particles in the server plugin. Do not enable the isosurface on lanes.
4. **Spills can fall through the floor.** In some server runs, spilled particles reached z = −32 m. Particle scenes need
   a thick floor collider under the bench, so a spill stays a spill that the GT can count.
5. **The lab server boots in about 4.5 min the first time** on a fresh box with new MDL materials (shader compile), and
   in 8–12 s afterwards. Lanes should warm the shader cache before the first particle episode.

## MuJoCo mirror (D24/D33/D65)

MuJoCo 3.12 (`mj_mirror.py`) used the same towel and cable, the same motion and the same GT as `probe.py`:
- **Cloth:** a flexcomp grid (31 × 31, `dof=full`, Young 2 MPa, Poisson 0.3, 2 mm thick), with the two corner vertices
  welded to mocap pinches. It runs at 40 ms per frame on one core (0.83x real time, 2,883 DOF). But the fold flung one
  corner off the table (corner distance 3.6 m), the same way in both runs. A one-vertex weld is not the multi-vertex
  pinch Isaac uses.
- **Cable:** a `mujoco.elasticity.cable` composite (E = G = 1.8 MPa from the same EI), its middle welded to a mocap hand.
  It went unstable, NaN and reset, at dt = 1 ms and at 0.5 ms with a softer weld, and never finished the route.

So no faithful mirror was shown. Family 2 and 4 cells stay on Isaac, as D99 already rules. A MuJoCo parity gate for
cloth and cable would be a separate study: multi-vertex pinches, `dof=trilinear`, and cable damping and timestep
sweeps. It is not needed for step 3.

## Build plan for step 3 (lab work)

Estimates are worker-days for one Opus-class worker each. Streams A, B and C can run in parallel from Nov 24. Stream D
gates the liquid tasks only.

### A. Lab server support (blocking; about 1 day)

Lab repo. Move `serve_era2.py`'s two fixes into the lanes' server, active only when the stage has a particle system or a
deformable, so lineage 8's stages run byte-for-byte as before:
- the particle write-back after `enable_fabric`;
- a GT op (`world.particles` / `world.deformable`): particle positions and cloth nodal positions in the bench world
  frame. **Done:** `world.particles` (era2-p-server, lab `0d53845`) and `world.deformable` (era2-p-cloth, lab
  `15ee87f`; GT kinds `fold` and `cable_seated` in `lab_autonomy/deformable_read.py`);
- a check that the floor under particle scenes is a thick collider.

Then extend `world.fluid` (openyam-bench's yam-pour hook) to any vessel prop.

### B. Task kit capability (about 2 days)

`tasks/kit`, keyed on the exam's `era: 2` / `families`.

**Prop builders:**
- a **vessel**: compound box-stave colliders plus a lathe visual. These are cheap and robust on the GPU; 20 staves held
  5.7k water particles with no leak.
- **liquid fill** (volume → particles at 2.97 mm, ρ = 1000) and **granular fill** (3 mm grains, bulk ρ, **adhesion 0**);
- **cloth** from a mesh (areal density → density × thickness, Young about 2 MPa);
- a **cable** (length, diameter, EI → capsule chain with D6 bending drives and no limits);
- **clips and fixtures**.

**GT kinds**, all with margins because particles are not bit-for-bit reproducible:
- `mass_in_vessel`: a fraction of a target, read in the vessel's frame;
- `mass_delivered`: grams in a region or on a balance pan;
- `spill_below`: grams outside every vessel;
- `fold`: corner distance and mirror-vertex error;
- `cable_seated`: links in the slot region after release, held for 2 s.

**Routines (the scripted teacher):**
- **pour:** the `robot_pour.py` sequence (top-down grasp → lift → lip-tilt), shown working;
- **scoop:** the OpenYAM holds a scoop tool by its handle (shares family 5's tool grasp) and follows the servo path;
  the path needs tuning, since it delivered 4 g of the 13 g scooped;
- **fold:** a two-arm edge grasp, then the arc;
- **route:** grasp a link, press it into the slot, release.

### C. Family 4 grasp work (about 1 day)

- Pick a towel corner off a flat bench with the fine-tip fingers: **not faithful as tried (0 of 12)**. Cloth tasks start
  with the towel draped over a rail or an edge, where the OpenYAM's pinch is shown working (3 of 3).
- **Bags:** tested (stable and contained under a pad squeeze, lift and 120 s hold); a robot grasp of a bag is not tried.
- **Wire harness:** 2–3 chains with tie points, plus connector insertion from family 1.
- **Taping:** out; no faithful adhesive model.

### D. Realism (gates liquids; about 1 day plus canary windows)

- **Done (era2-p-look, Nov 23; see "Stream D results" above).** The tea look on the per-render marching-cubes surface
  passes the pooled D86 canary on the real robot pour: 7/12 against the dressed control's 6/12. Granular (6 vs 7),
  cloth (6 vs 7) and cable (5 vs 7) pass too. Mid-pour, Jane reads the tea as "an orange object", never as liquid.
- **Find a liquid look the canary passes**, in this order:
  - a tinted liquid with overlapping wide points (being tried, `liquid/v6*`);
  - a per-frame mesh of the particles produced by the server plugin (for example GPU marching cubes; Hegemon-side cost
    to be measured);
  - as a last resort, opaque coloured liquids only.
- Textures for the towel and the cable jacket; coloured granular media; dark, contrasting dishes.
- **Run the D69/D86 canary per family on real heroes before any of these tasks is admitted.**

### E. Lanes and performance (about 0.5 day)

Measured physics cost in the lanes' server: base 6.5 ms/tick; liquid +3.1; granular +1.5; cloth +3.7; isosurface +15
(do not use it).
- **Episode length:** particle episodes run at 0.35–0.45x real time against 0.55 for the base scene. A 60 s episode
  takes about 140–170 s of wall time plus cameras.
- **GPU load:** one liquid server keeps the GPU 80 % busy and holds 4.7 GB.
- **Lane packing:** `stage/lanes.py` needs a per-family lane weight (for example, a particle lane = 2 slots). Cap it at
  3 particle lanes per g7.8xlarge until a multi-lane run measures it.

### Shipped: stream A for particles, and stream E (worker era2-p-server, Nov 23)

Lab `0d53845` (+ `a16557e`, `aeba955`), jane-hegemon `95994cb`. Verified on one g7.8xlarge (campaign `jh-era2-p-server`,
1,488 s, about $0.85), lab `a16557e`, T421 stage. Raw results: `/data/jane-hegemon/era2/p-server/`.

- **The gate** (`robots/tools/serve_lab.py` + `robots/lab_autonomy/particle_world.py`): right after the stage opens, the
  server checks for a particle system or set, or a deformable body. Only then does it:
  - keep `/physics/updateParticlesToUsd` on after every `enable_fabric`;
  - run the thick-floor check before play. If the floor under the particles is not a solid collider at least 5 cm
    thick, it adds an invisible solid box (`/World/FloorSolid`) flush with the floor's top. The lab stage's floor is a
    0.2 m triangle mesh, so the box gets added there. T421's kit stage already has a solid 0.1 m floor, so nothing is
    added.
- **Non-particle stages are unchanged** (`gate_check.py`, T421 with the old tree `eb78b70` vs the new one): all 54
  `/physics/*` carb settings are equal (the write-back stays off), and so are the stage prims and schemas, the session
  layer and the PhysX record. After 90 held frames the arm joints differ by 3.4e-5 rad, which is under the old-vs-old
  run-to-run spread (5e-5 rad). The only additions are the passive ops `world.particles` and `world.deformable`.
- **GT op `world.particles`:** positions and per-particle mass in the bench world frame, grams per region (`vessel`,
  read in the vessel's live frame; `on` a pan; `box`), `outside` (the spill), `below`, `lost`. Its helpers are
  `mass_in_vessel`, `mass_delivered` and `spill_below`. `world.fluid` now reads any vessel prop. `world.deformable` is
  the cloth hook, filled in by era2-p-cloth.
- **Liquid pour through the real gate** (`robot_pour.py`, alone): `world.particles` read 102.6 g in the beaker; the
  client's own count read 102.25 g. The rest of the 150.0 g: 47.4 g spilled (outside every vessel), of which 1.86 g
  fell below the bench; 0 particles lost through the floor. The particles move in the cameras that see them (the
  stream in `wrist_r`, the fill in `top`).
  - Physics: 10.9 ms/tick, rising to 13.5 while pouring. Wall time 98 s; 3.9 GB of GPU memory; GPU 53 % busy.
- **Granular scoop** (fixture servo): over the episode the dish went from 267.7 to 255.6 g. 8.9 g reached the weigh
  boat and 3.2 g stayed outside both. 0 particles lost.
  - Physics: 8.3 ms/tick, 77 ms per frame.
  - White grains on the white bench barely show in `top`, and the wrist cameras do not see the dish (realism item D).
- **Shader warm** (`robots/tools/particle_warm.py`; lanes run it once per box and lab commit): on the fresh box it
  took 13 s to boot and 25 s for the first camera reads. The ~4.5 min first boot did not recur. T421's first boot
  afterwards took 31 s.
- **Three particle lanes on one box** (three concurrent robot pours):
  - per lane: physics 19–23 ms/tick, rising to 29.5–30.6 while pouring (2.1–2.3x the single lane), and 191–195 s of
    wall time per pour;
  - box total: 1.5x the throughput of one lane;
  - GPU 86 % busy on average (96 % peak); memory 12.1 of 32 GB (3.9–4.2 GB per server);
  - GT: 105.4 / 103.0 / 105.2 g in the beaker, lost 0 / 1 / 0 particles.
  - **The cap of 3 holds:** memory has room, but the GPU is saturated at 3, so a fourth particle lane would add little
    throughput. Expect 0.14–0.2x real time per particle lane on a full box.
- **Lane weight** (`stage/laneweight.py`, keyed on `era: 2`): a family-2 or family-4 cell weighs 2 slots, with at most
  3 such lanes per box. The exam keys `era2.lane_weight` and `era2.particle_lanes_max` override these. A weight-2
  lane's `lane.sh` first runs the warm (flock plus a stamp). Era-1 exams reserve, pack and script lanes exactly as
  before.
- **Not done:**
  - The per-cell $ split (`usd`) still divides the box by its slot count, not by the lane's weight.
  - The scoop was not filmed with coloured media.

### Order for Nov 26

1. A first.
2. B and C in parallel.
3. Then the family-2 and family-4 task sets (3 known + 2 first-time each). Lead with:
   - scooping, dosing and cable tasks (lowest realism risk);
   - the towel fold.
4. Pour tasks only once D's look has passed the canary.

If D slips, family 2 enters with granular tasks only; that is still 3 + 2 tasks. Report the slip, as D99 requires.

## Scripts (lab repo `tools/isaac/era2_particles/`)

| file | what |
|---|---|
| `probe.py` | the standalone feasibility probe. Cases: `liquid` (tilt-motor pour, `--robot` for a free cup), `powder` (scoop servo), `cloth` (two-corner fold), `clothpinch` (friction pinch), `cable` (route into a clip). It reports step time per frame, a GT timeline, the final hash and finiteness. `--export-layer` writes the case as a stage sublayer plus its fixture schedule |
| `serve_era2.py` | the lanes' eval server, unchanged, plus a plugin: fixture schedule replay, the particle write-back fix, and the `era2.gt` op (USD points for particles, tensor view for deformables) |
| `bench_render.py` | the case in a kit stage, run through the server and the robot cameras plus `veil/camera.apply`, with timing and GT. `--client robot_pour` runs the robot |
| `robot_pour.py` | the OpenYAM grasp, lift, carry and lip-tilt pour, with GT |
| `mj_mirror.py` | the MuJoCo 3.12 cloth and cable mirror attempt |

Raw results live in `/data/jane-hegemon/era2/particles/` (`results/*/result.json`, frames per case).

## Prior art used

- The yam-pour film (openyam-bench `sim/fluids`, `sim/demos/pour_bake.py`, Nov 11, Isaac 6.1): PBD water parameters, a
  bimanual all-physics pour baked offline, and the `world.fluid` server hook. Its isosurface look was rendered offline
  from a bake, which is not possible on lanes.
- `assets/equipment/lab_coat/cloth_trial`: the Isaac 6.1 surface-deformable coat, and the note that the CPU tensor view
  lacks nodal positions (the GPU view has them).

## Known gaps (overseer ruling, Nov 23)

These are not simulated and not in any exam. They are never approximated with scripted motion, kinematic teleports or
stand-in physics. Each is re-checked when PhysX, Isaac or the lab can model it faithfully.
- **Cohesive powder (clumping):** with the PBD granular model, any cohesion ≥ 0.01 collapsed the grain bed and leaked
  grains through walls (era2-particles, three settings). Family 2 covers free-flowing granular media only.
- **Taping (adhesive tape):** PhysX has no adhesive model. Family 4 covers cloth, cables and the wire harness.
- **Bags:** tested, not a task yet. A closed bag with a rigid box stays stable and keeps the box inside under a pad
  squeeze, an 80 mm lift and a 120 s hold (300 s episode). No OpenYAM grasp of a bag was tried.
- **Picking a towel corner off a flat bench:** the OpenYAM's fine-tip fingers did not (0 of 12 tries). Cloth tasks
  start hanging or draped.
- **A MuJoCo mirror for cloth and cables:** none was shown faithful, so families 2 and 4 run on Isaac only.
- **Liquid look:** if a liquid pour does not pass the realism canary by step 3, family 2 starts with granular tasks
  only, and liquid realism work continues for lineage 12.
