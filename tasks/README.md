# First-time tasks (`tasks/`)

Brand-new tasks for the first-time split (D44, lineage 3+). Each task is a package `tasks/<TID>/` (TID = `T` + 3
digits). The kit in `tasks/kit/` runs a package end to end on an Isaac box without editing physical-ai-lab's task
registry. The interface with the compiler is in `/data/jane-hegemon/briefs/first-time-contract.md`, under "Interface:
kit ↔ compile":

    from tasks.kit import base_episode
    spec = base_episode(Path("tasks/T302"), "v:offset", "hard", 960056)   # one learning.eval.batch episode spec

`stage/ftexam.py` (ft-plumbing) adds the floor, jev, crystal, cell_key and jh fields and the work order. Only the
exam's allowlist decides which packages ship to a box (`stage.firsttime.bundle_tids`, read by `stage/box.py`
`bundle_task_dirs`). The kit code (`tasks/__init__.py`, `tasks/kit/`) is in every bundle.

Jane never sees a task id, seed, condition or profile name. She sees the task's **work order** (floor language, like
the P4a ones) and its **station label**. `floor/escalation.py` shows both and refuses to send any message that names
the id.

## A package

| file | what |
| --- | --- |
| `task.json` | everything the kit and the compiler read (below) |
| `scene.orb` | the OrbLang scene: the OpenYAM bench (`include "../../orb/anvil-openyam"`, never re-authored), the new fixtures, props and lighting |
| `isaac/setting.usda` | the Isaac setting layer, built from `scene.orb` by `python3 -m tasks.kit.build <TID>` (committed; `scene_sha256.isaac` pins it) |
| `routine.py` | `Routine`: the scripted station routine, usually just `tasks.kit.routine.PickPlace` |
| `gt.py` | `score`: the referee, usually `tasks.kit.gt.score` over `gt_cfg` |
| `__init__.py` | makes the package importable as `tasks.<TID>` on the box |

Orb build outputs (`build/`, `.orb/`, `orb.state.json`) are git-ignored.

`task.json` keys:

- Identity: `id`, `title`, `setting`, `lighting`, `objects`, `goal`.
- `challenges`: `[{condition, what}]`.
- `conditions`: `nominal` first, then `v:<challenge>`.
- `profiles`: `reg`, `hard`.
- `backend`: per condition. Isaac only for now; the kit refuses anything else.
- `scene_sha256`: `{mjcf, usd, isaac}`, written by the build.
- `routine`, `gt`: `module:attr`.
- `horizon_s`, `episode_timeout_s`.
- `work_order`, `station_label`: Veil-clean and naming no id. The compiler lints the work order, and
  `floor.escalation` lints both.
- `layout`: per item `at` (x, y and z of the support, in metres, with the bench at the origin), `yaw_deg`, `rpy_deg`,
  `jitter_xy`, `jitter_yaw_deg`, `rel` (placed in another item's frame), `absent`. Plus `conditions.<cond>` overrides
  for items and lights.
- `finishes`: surface finishes for the Isaac setting layer (Orb gives every visual one flat colour at roughness 0.55):
  rules with `colors` and/or `items` (+ `of_color`) setting `roughness`, `metallic`, `clearcoat`,
  `clearcoat_roughness` (tasks.kit.build, looks only). Scenes are dressed for realism from the site itself: labels,
  tape, print, wear, site clutter outside the work regions, lights at the site's own levels (the camera keeps the lab's
  fixed exposure, so a white surface under a 30 klm high-bay simply clips). The build also smooths every visual (never a
  collision shape): cylinders become 96-sided meshes with smooth normals and boxes thicker than 4 mm get rounded edges
  (r <= 3 mm; labels, tape and print stay flat), because the renderer's implicit shapes read as faceted, knife-edged
  primitives close up. A finishes rule may also set `texture` (grime, fibre, wood, brushed, speckle, plastic, rubber or
  none; default grime) and `texture_m` (metres per tile): tasks.kit.textures writes tileable maps to isaac/textures/
  (committed) that multiply the material's colour (albedo variation, specks, grain, streaks, scratches) and vary its
  roughness by +-0.1, so surfaces are never one flat colour; the meshes carry UVs in tiles of their material's
  texture, offset per part.
- `dressing`: real product and fixture models from the NVIDIA Isaac 6.1 / SimReady asset library (the same S3
  library the lab's own Miami office scene references), placed outside every work region:
  `{"asset": "wh:SM_CardBoxA_01" | "office:SM_KeyboardPC" | "hospital:..." | "props:..." | "simready:..." | URL,
  "at", "yaw_deg" | "rpy_deg", "scale"}`. The build switches off every collider and rigid body of these models (looks
  only, never an obstacle; the model's .usd is fetched once to find them) and they never enter the MJCF. The box
  fetches them (and their textures) when the stage opens. Use them for the site's background instead of box
  primitives: a scene built only from boxes reads as a mock-up.
- `dressing_level` (D55): absent or 1 = the kit's own dressing above (byte-identical episodes and stages). 2 = the
  kit realism layer on top: `realism: {"site": <profile>}` names the kind of room (tasks/kit/realism/sites.py:
  greenhouse, cold_room, library_back, pottery, pharmacy, bike_shop, optician_lab, bakery, battery_lab, rental_house,
  workshop) and `python3 -m tasks.kit.realism.build <TID>` writes `isaac/realism.usda` + `isaac/realism/*.jpg`
  (committed) and pins `scene_sha256.realism` (base_episode refuses a changed layer). The layer is visual only: worn
  CC0 photo materials (tasks/kit/realism/textures) on every large visual surface, a visual floor sheet over the
  collider floor, wall services on the setting's own opaque walls, fixture housings with emissive diffusers on the
  rig's own lights (the rig is never changed), shelving with the site's products, all render-only under
  /World/Dressing and kept out of the robot's reach (1.3 m below 2.2 m), 0.1 m off every setting prim, out of the
  hero view and of sun shadows on the bench. `python3 -m tasks.kit.realism.check <TID>` proves it on the composed
  episode stages (the D48 compare; tasks/kit/tests/test_realism.py). A task re-validated at level 2 keeps its
  level-1 record in `validation_level1`. Level 3 (D66, `tasks/kit/realism/level3.py`) and level 4 (`tasks/kit/realism/level4.py`: the room's
  image-based light from a CC0 indoor HDRI at the brightness the task's own rig implies, the RTX light-transport
  settings of D54, per-episode fixture variation, and library carton meshes fitted to the cartons' boxes; assets,
  sha256s and licences in `tasks/kit/realism/assets4/manifest.json`) go on top, each only under its exam key
  `tasks_kit.dressing` (`kit3-…` / `kit4-…`, recorded in task.json `realism.l3_key` / `l4_key`).
- Place `spots` + `spots_any: true`: a position counts as taken when anything stands in it (another order's parcel),
  not only the target item.
- `routine_cfg`: the target item (its size, mass and friction; `faces` = which dimension may stand up; `colour` =
  a class in `colours`, or `not:<class>`), the `pick` / `place` / `place_check` / `aside` regions, `movable`,
  `grip_depth`, `lift_m`, `retries`, `wide_m`, `edge_m` (the height step that splits blobs), `hm_res`, `top_band` (how deep below an item's top the top face reaches; an oblique view adds side), `support_tol`
  (how far a fitted support plane may sit from the region's surface_z before the configured one is used). Several items
  in order go in `steps: [{target, pick, place, place_check, say}, ...]`.
  - A `place` region may carry `on_item` (stack on what an earlier step set down, centred where it was seen),
    `spots` (a row of positions: the first free one), or `item_yaw_deg` (a cutout the item fits only at that yaw).
  - `place_check` is the same spot seen from a lower support, such as the floor of a cutout. It verifies the place
    and finds another step's item left there, which is then moved to its own place.
  - `colours` and `grey_card`: items told apart by their top colour, classified by the nearest reference after the
    teacher's grey-card check.
  - `reorient` (opt-in, D58; the challenge `kit:reorient`): the item may lie on its side. The routine's detector, run
    after the pole camera's look over `pick`, takes a blob as high as one of the item's two other dimensions (within
    `tol_m`, default 8 mm) whose top face is the remaining dimension x the standing height as "lying on its side". The
    standing height must exceed that width by >= 2 cm, so the length's direction is clear. Keys, all optional:
    - `axis`: `"x"` or `"y"`, the item axis it was tipped about (`"x"` = it lies on its y dimension); default either.
    - `top_rgb`: the colour of the item's top end (a cap, a lid). The end band nearer it in chromaticity is the top;
      without it the routine cannot tell up from down.
    - `grip_from_top` (default 35 mm), `grip_below_mid`, `steps` (default 6).

    The teacher grasps the item from above, across its width, near its top end, and pivots it up on its bottom end's
    lower edge, which stays on the support. The grasp pose is turned 90 degrees about that edge in `steps` straight
    moves, so the item keeps its pose in the fingers the whole way. (Turning the item in the air needs the pinch to
    resist a turning slip. It did not: in sim the item lagged the hand by about 35 degrees.) The item ends standing
    where its bottom end lay, with the hand level and pointing along its former top-end direction. The open hand goes
    straight up off its top, the arm parks, and the normal pick follows.

    Reach (offline IK, lab models): the level end pose needs the item about 15 cm tall or more, lying well out (x about
    0.50-0.53 m) with its top end pointing away from the robot and toward the side of the arm that stands it up, for
    example the left arm at y about +0.10..+0.14 with the top end at +3..+27 degrees. Check every validation seed with
    an offline plan before authoring. In the mainline the detector stops the attempt with "the item is lying on its
    side", withheld as `kit:reorient` (listed only when `reorient` is configured). REGRASP or REPLAN_TO_OBSERVED
    restores it under the exam key `tasks_kit.restore_branch`.
  - The challenge condition is plain layout: `layout.conditions["v:tipped"].items.<item>` with `rpy_deg` [90, 0, 0]
    (about x) or [0, 90, 0] (about y), and `at` z = the support + half the lying height.
  - `unstack` (opt-in, D58; the challenge `kit:unstack`): another item may sit on top of the item. The detector, run
    after the pole camera's look over `pick`, takes a blob as "something stacked on the item" when it is as high as the
    item's standing height plus the height of an `item_sizes` entry (within `tol_m`, default 8 mm) and has that entry's
    footprint (+2 cm, at least 60 % seen). Keys: `items` (which `item_sizes` entries may sit on it; default all but the
    item) and `aside` (the region key it is set down in; default `aside`). The teacher lifts the top item off with the
    existing `move_aside` into that region, then does the normal pick. In the mainline it stops with "something is
    stacked on the item", withheld as `kit:unstack` (listed only when configured). REPLAN_TO_OBSERVED restores it
    under `tasks_kit.restore_branch`. The condition is plain layout: the top item with `rel` set to the item and `at`
    z = the item's top + half its height.
  - `slide` (opt-in; the verb push/slide; the challenge `kit:reslide`): the item is pushed along its support into a
    region, never grasped (`target.grasp: false` marks one the hand cannot lift). Keys:
    - `to`: `{center, half, surface_z (default the pick region's), yaw_deg (optional: the item's major axis must end
      there, e.g. square in a slot or against a stop; the snag detector's reference), box_yaw_deg (the region's own
      yaw, default yaw_deg)}`;
    - `dir_deg` (optional: a fixed push direction; default from the item's centre toward `to`), `contact_h` (the
      fingertips' height above the support, default 0.4 x the item's height), `step_m` (0.03), `max_steps` (12),
      `yaw_tol_deg` (12), `turn_step_m` (0.03), `max_turn_pushes` (10), `lift_m` (0.04) and `over_m` (the item's depth
      along the push + 5 cm) for the lift-over.

    The routine looks with the pole camera over `pick` and `to` together, brings the closed hand down behind the item
    on the line through its centre (the arm on the side the line starts from; the closed fingers' flat front face
    leads, 1.5 cm behind the item), pushes `step_m` (plus what the last push lost to the arm's give), lets the arm
    settle, backs off 1 cm and looks again, re-aims the hand at the push height behind the item so the next push goes
    through the item's new centre, and stops when the centre is inside `to`. The geometry is in
    `tasks/kit/slide.py` (plain math, tested in `tests/test_slide.py`). The snag detector (after every look): the
    item's yaw more than `yaw_tol_deg` from `to.yaw_deg` (else from its yaw when the slide began), or less than 5 mm of
    travel in two pushes in a row. The mainline then stops with "the item sits turned off the line it has to slide
    along" / "the item turned while being pushed" / "the item stopped moving while being pushed", withheld as
    `kit:reslide` (listed only when a step slides; restored by REPLAN_TO_OBSERVED or REGRASP under
    `tasks_kit.restore_branch`). The teacher turns a turned item back with short pushes at its rearmost corner (the
    push acts off the centre on that side) until it is square within half the tolerance, or lifts a stuck item that
    it can grasp over what stops it (a lip), then goes on pushing. The challenge `v:snag` is plain layout: the item
    25-35 degrees off `to.yaw_deg`, or a lip or rubber strip in its path. Score it with `in_region` + `at_rest` +
    `not_lifted` (the last limited to the conditions where no lift-over is expected).
  - `insert` (opt-in; the verb insert; the challenge `kit:reseat`, D79's worker ft-tasks-5): the item is seated in a
    fitted dock, charger or tray pocket (the `place` region, with `item_yaw_deg` the dock's axis so the release squares
    it; `place_check` = the pocket's inside, its walls left out). Keys: `yaw_deg` (the dock's axis), `seat_tol_m`
    (0.006: the item's top within this of its seated height), `pos_tol_m` (0.015: its centre from the dock's),
    `yaw_tol_deg` (8), `look_widen_m` (0; how far the dock look reaches past `place_check`, so an item hanging on the
    lip is seen whole, not clipped to the pocket). The routine looks at the dock first, acts, then looks again (the act-and-look loop of `slide`):
    seated within the tolerance -> done; empty -> the normal pick and place into it; something hanging on the lip (a
    blob over the pocket higher than the seated item by more than `seat_tol_m`, at most 60 % of its long side, with the
    item's footprint) or the item off its seat (turned or off centre) -> the mainline stops with "the item is not seated
    in the dock: ...", withheld as `kit:reseat` (listed only when configured; restored by REPLAN_TO_OBSERVED or REGRASP
    under `tasks_kit.restore_branch`). The teacher lifts it off the lip (a top-down grasp across its width at its seen
    top), squares it to the dock (the release turned by the yaw it was held at) and seats it again, up to `retries`
    times. The challenge `v:jam` is plain layout: the item over the pocket at the lip's height, turned 25-30 degrees
    (so its footprint cannot drop in) and tilted a few degrees. Score it with a tight `in_region` (the seated centre) +
    `upright` (a few degrees) + `at_rest` + `released`.
- `gt_cfg.checks`: the ground-truth checks. Kinds: `in_region`, `upright`, `at_rest`, `released`, `left_start`,
  `not_moved`, `joint`, `not_lifted` (the item's highest stage z over the episode, followed at 10 Hz by the referee's
  own monitor, at most `max_rise_m`, 5 mm, above its layout z: pushed, never carried).
- `hero`: the camera for review renders.
- `validation`: the five verdicts, the deciding numbers and the sealed run path. Nothing else goes here.

The seed for an offset is `960000 + 20 × (condition index × 2 + profile index) + offset`, in `tasks.kit.seed_for`.
Scored first-time dev uses offsets +0..+R-1. Validation uses **+16..+19 only** (D41).

## How an episode runs

1. **Compile (devbox).** `stage/ftexam.py` calls `base_episode`, which returns the task, the seed, `params.kit` (the
   seed's layout, condition and scene hashes), `batch_module: "tasks.kit.batch"` and `ft_station`.
2. **Lane.** `stage/lanes.py` launches `python -m tasks.kit.batch` for a lane whose specs ask for it. P4a lanes are
   unchanged and still run `learning.eval.batch`.
3. **Box.** `tasks.kit.batch` is learning.eval.batch with each episode subprocess run as `tasks.kit.episode`. That
   registers every bundled package with learning.eval (`tasks.kit.register`), then runs `learning.eval.episode`.
   Registration covers:
   - a TaskSpec per task;
   - the GT checks;
   - the station cameras;
   - the Jev supervisor's retry/withhold hooks;
   - TASK_TEXT, set to the work order.
4. **Stage.** `tasks.kit.stage` writes the episode's USD stage from these parts:
   - the setting layer;
   - the lab's robot cell (`robots/openyam_cell.usda` at `/World/Bench`);
   - the lab's GPU PhysicsScene and camera exposure;
   - the seed's prop poses and light overrides.

   There are no limits or clamps anywhere.
5. **Routine and referee.** The routine runs on lab_autonomy's Transfer and perception. Its challenge branches
   (look again, slide or move a front item aside, regrasp, reorient, unstack, reslide, reseat) are withheld in the mainline unless the
   supervisor's decision restores them. The referee scores from simulator state only.

   The restore works only when the spec carries `params.kit.restore_branch`. `stage/round.py` `exam_hooks` sets it
   from the exam key `tasks_kit.restore_branch` (lineage 4+, D58), and `tasks.validate` sets it for T4xx and later
   tasks. Without it, `run()` consumes the decision before the attempt and the branch stays withheld. Lineage 3 runs
   that way, byte for byte.

## Era 2 families (D99): articulated, in-hand, lab handling (era2-fam-a, Nov 23)

A task's family is task.json `family` (0-9, D99; absent = 0, pick-and-place). Three families have kit support of
their own, each in a new module; a task without their keys runs byte for byte as before.

**Lighting (D99 note 9).** A canary failure is never answered by moving the task into a dimmer room. When you choose
a new task's room, look at your family's ledger entries: if half or more are `dim`, the next task is `normal`,
`bright` or `variable`, and each family needs a `bright` or `variable` task by step 2. `python3 -m tasks.diversity
lighting --step N` prints the mix that `scripts/era2.py plan` checks. The plan gates on it from step 2 (see
docs/concepts/era2.md, "Lighting mix and the canary log"). Every canary verdict, pass or fail, is logged with its room
and lighting label in `/data/jane-hegemon/era2/canary-log.md` (built by `scripts/canary_log.py build`).

| family | kit module | package keys | teacher | referee kind |
|---|---|---|---|---|
| 3 articulated | `tasks/kit/articulated.py` | `articulated: [{id, body, joint, type, anchor, dir, damping, spring?, affordances}]`; `routine_cfg.articulated {dir, closed_xy, goal_m, over_m, tol_m, load_kg}`; a condition's `layout.conditions.<c>.joints {"<body>/<joint>": {damping, stiffness, target}}` | `make_articulated()`: find the handle bar, grasp it top-down, pull straight along `dir`, release, look again, re-pull the rest | `joint` (machine.list, `machine` = the articulated `id`) |
| 7 in-hand reorienting | `tasks/kit/inhand.py` | `routine_cfg.reorient {top_rgb, axis?}`; the nominal layout lays the item on its side | `make_reorient_up()`: the kit's pivot as the task's own (never withheld) skill, then the pick and place | `face_up {object, axis, max_tilt_deg}` |
| 8 precise lab handling | `tasks/kit/labhandle.py` | `rack_orb()` / `rack_cells()` author the rack in scene.orb; `place.spots` = its cells | the kit's `PickPlace` with `hm_res` 0.002 and a release engaged a few mm in the cell | `in_slot {object, slots, floor_z, height, tol_xy, tol_z, max_tilt_deg}` |

**Articulated props.** The moving part is an ordinary dynamic Orb item. `python3 -m tasks.kit.build` joins it to the
world with one PhysX prismatic or revolute joint (+X of the joint frame = `dir`, so the coordinate is the opening, 0 at
the authored pose), a drive with stiffness 0 and the runner's or hinge's damping (SI in task.json; a revolute drive is
per degree in USD), `customData.exowatt {id, state_api}` on the body so `lab_autonomy.machines` lists it like any lab
machine (live joint coordinate and `aff_<name>` frames), and **no joint limits**: the stops are the prop's own collision
geometry, as in lab-equip's cabinets (a drawer front overlapping the carcass, a tab on its back panel meeting the front
rail). A start opening is plain layout (the body's `at` moved along `dir`). Not modelled yet: Coulomb friction on the
joint (PhysX joint friction exists only for articulation joints; the drag is viscous), detents and latches (they need a
mechanism in geometry, like cabinet_short_1's cam, or a behaviour script), helical joints (screw caps: step 2 with tool
use).

**Authoring three more tasks per family, quickly** (the prototypes T931, T971 and T981 are the templates; generator:
`/data/jane-hegemon/sealed/ft-validate/_fama/gen_fama.py`):
1. Copy a READY task of an admitted room (room geometry, stock, dressing, finishes and light rig exactly as admitted),
   drop its hero parts, add the family's parts, and set `family`, `authored_for`, `conditions` (nominal + 2) and the
   family's keys above. A finishes rule may name only colours the scene still has (the build refuses others).
2. Family 3: keep the handle's projection from the carcass at 65 mm or more and the handle bar's top 6 mm above its
   posts (`top_band` 0.004): the gripper's housing is wide along the closing direction, and a 47 mm bow handle left no
   grasp (T931 v1). Pull distances up to ~11 cm toward the robot from x ~0.50 reach on either arm. A lid or door:
   `type: revolute`, `dir` = the hinge axis right-handed so + opens. Its teacher is `make_hinged()` (era2-f3-known,
   T932/T933): `routine_cfg.hinged {axis_pt, axis, closed (the handle bar's top centre, closed), goal_deg, over_deg,
   tol_deg, tol_hi_deg, step_deg, arms, outer (the closed leaf's outer normal), side_margin_m, door {width, height,
   thick, bottom_z, leaf_dir}, clear?}` (+ `aside`, `item_sizes`, `movable` for `clear`). It grasps the bar top-down
   and turns the grasp pose about the hinge axis in 6-degree straight steps (the hand turns with the door, so nothing
   fights the hinge); the arm holding the handle stays on the leaf's outer side, so a vertical door on a 200 mm leaf is
   swung hand over hand (T932: right arm 0 -> 46 degrees, left arm 46 -> 103; each run of the mainline does one
   grasp, a re-run continues). The turn ends where the hand can back straight up off the handle. It closes a door the
   same way (`goal_deg` 0, `over_deg` into the stop). `clear`: an item standing in the leaf's sweep (between the seen
   angle and the goal) is set aside first (move_aside), withheld in the mainline as `kit:unstack` ("something stands
   in the door's swing"): a re-run does not remove it. Not modelled: a lid on a horizontal hinge (a top-down grasp
   cannot follow a lid past ~60 degrees; the bar's height changes, so the handle match needs another size), Coulomb
   hinge friction, catches and springs. **The reference runs the task's own routine as its mainline** (the library
   only decides after a failed run): T932's plain nominal cells pass the reference 7/7 even hand over hand, so a
   family-3 task needs challenge conditions whose recovery is a withheld branch a plain re-run cannot replace.
3. Family 7: reuse a validated reorient layout (lying x ~0.50, top end pointing away and toward the arm that stands it,
   T576's v:tipped) and vary the face it lies on (`rpy_deg` [90,0,0] or [0,90,0]) or its yaw by <= 15 degrees; score
   with `face_up` on the marked face's normal.
4. Family 8: `rack_orb(inner = item diameter + 2 x clearance, wall 0.010, depth >= half the item's height)`: the 10 mm
   walls' chamfers capture +-6 mm (the pole camera puts a 20 mm vial's centre ~3 mm off; 4 mm walls failed every
   cell). Release target 4 mm into the cell (`drop_clear` = depth - 0.004), grasp the top 6 mm (`grip_depth` 0.006) so
   the fingers stay above racked neighbours; `spots` + `spots_any` for "the first free cell".
5. What the prototypes taught (Nov 23 numbers): a straight drawer pull is NOT first-time material: the frozen
   reference (D83) opened T931's drawer 23/24 (bar 0.6), because a top-down grasp plus a straight line is already in
   Jane's library. Family-3 tasks need what the library lacks: a hinged lid or door (an arc about the hinge), a latch
   or detent to beat first, a two-hand hold-and-pull, or a drawer whose handle must be found among others. Family 7's
   pivot reaches only a narrow band of poses (an offline sweep: `_fama/ro_sweep.py` on the box, IK only, both lying
   faces): lay the item where the sweep is green and keep yaw jitter <= 6 degrees. Family 8: T981's teacher seated the
   vial 22/24 (two vials, released off-centre along the finger pads, wedged 15-20 degrees tilted in the chamfered
   mouth, 21 mm proud); closing
   that gap needs a wrist look over the cell before release, or a guarded insertion (floor/touch.py, force_moves).
   era2-f8-known (T982-T984) closed it with `labhandle.PrecisePickPlace`: a wrist look straight down over the item
   BEFORE the grasp (the pole camera put 20 mm tubes 2.8-4.2 mm and a 45 mm pot 5 mm off), so the grasp, and with it
   the release, is centred; it runs in the mainline (basic motion). A racked tube's top is seen only partly by the
   pole camera (its footprint test fails: minor 19 mm) and the ring of wall tops round an empty cell is a blob of its
   own: `precise.cell` checks a cell by height instead. Multi-step tasks keep each step's chosen cell (`use_step`);
   colours must be read in the room's own light (2700 K turned a #a8322c lid into rgb 220/125/50, navy to 146/126/74).
6. Build (`buildall.sh` pattern: build, realism levels 2-4, check), smoke one seed per cell on the box, then the
   contract: `tasks.validate --checks 1,4,5`, `tasks.reference check`, the canary windows. Prototypes keep task.json
   `status: "prototype"`: `tasks.validate.set_pool` then writes `pool: "prototype"`, never `ready`.
7. Family 3's own recoveries (era2-f3-ft; D99 note 6: headroom is a withheld recovery a re-run cannot replace).
   `make_sequence()` (`tasks.kit.articulated:Sequence`) runs `routine_cfg.steps` in order: a step with its own
   `articulated` dict is a straight handle or knob move (`close: true` pushes back to `goal_m`; `hold: true` keeps the
   grasp, the next steps use the other arm and the hold is let go at the end), any other step is the kit's pick and
   place. A step's `latch` (`{branch, why, free_m, target, pick, articulated}`) is a bolt or spring catch on the
   drawer: the pole camera reads its knob; drawn less than `free_m` it holds the drawer shut, and the routine draws
   it first (`branch: "unlatch"`) or draws and holds it with one hand while the other pulls (`branch: "hold"`). Both
   branches are withheld in the mainline (the routine stops with `why`) and restored by the decision REPLAN_TO_OBSERVED
   (unlatch) or REGRASP / REPLAN_TO_OBSERVED (hold). The nominal condition starts with the latch drawn (a plain pull);
   the latch is engaged only in the challenge conditions. T935 (bolt) and T936 (spring catch) are the pattern; the bolt
   or catch is an ordinary jointed body (prismatic, damping; a catch's return spring is its drive stiffness), stops
   are geometry (a keeper's end wall on the drawer front, a barrel end), no joint limits.

**Family 7 beyond the pivot (era2-f7-ft, Nov 23).** `tasks/kit/inhand.py` also has `make_turn_yaw()` (routine_cfg
`turn {end_rgb, end_yaw_deg, tol_deg}`: pick top-down, turn the item about the vertical in the hand by its marked end's
seen colour, set it down marked end toward `end_yaw_deg`; referee `face_up` with `toward` for the marked end and plain
`face_up` for label up) and `make_handover()` (routine_cfg `handover`: one hand picks a flat item across its width and
rolls it a quarter turn about its length, the other takes it across its thickness and lowers it on edge into a slot;
referee `face_up` with `either`). Per D99 note 6 the turn or handover is the mainline; the headroom is the challenge
`relay` (routine_cfg `relay`, a region): the item lies outside the reorientation's reach band (offline IK on the box:
`_f7ft/relsweep.py`), so the recovery, withheld in the mainline as `kit:relay`, first sets it down within reach. T975
and T976 (turn, relay): reference 0.33 on both (nominal 8/8, the relay cells 0/16). The handover's first task (a flat box filed on edge in a 43 mm divider
slot) is dropped: 0/6 smokes left it standing in the slot (the exchange itself held: the taker closed on 35 mm and the
item stayed in hand); its package is kept at `_f7ft/handover-proto/`.

**Family 7, lineage 10: a challenge that reaches Jane (era2-f7-s2, Nov 24).** In lineage 9's Jane-on smoke the
`v:facing` cells of T972-T974 never asked Jane: FlipOver's facing stop latched, so each re-run failed with other words
and the library answered each new failure class confidently. `tasks/kit/inhand2.py` (lineage 9's inhand.py stays as
frozen) holds the rule: the challenge stop is a check made before any motion from what the pole camera sees, with ONE
fixed sentence free of the library's failure keywords, that never latches (a re-run or a look again reaches the same
stop, so the repeat trigger asks Jane at the second decision), and whose recovery only REGRASP restores (no rung of
the library's unknown-cause ladder runs it by accident). `make_end_for_end()` (routine_cfg `end_for_end {say,
end_yaw_deg, rest}` + a `rest` region, on top of `reorient`): the kit's pivot stands a lying box up marked end on top
(the mainline); lying with its marked end the way no hand can pivot it from, the stop is withheld as
`kit:end_for_end`; the recovery picks it top-down, turns it end for end in the hand, sets it down lying at the rest and
pivots it there. `make_flip_over_l10()`: FlipOver with the same non-latching stop (not yet run in the sim: no task uses it). T977 (Jane on, lineage 9's seed
champion): v:facing 3 of 4 cells won after one Jane call (REGRASP), v:facing_left 4 of 4; 0 cells won or lost alone.

## Family 9: long multi-step jobs (D99; era2-multi, Nov 23)

One work order, **3 to 6 ordered sub-goals across at least two families, where a later step needs an earlier one's
result** (the drawer must be open before the part comes out; it is closed only after). Three placements in a row are
not a long job. Kit module: `tasks/kit/multistep.py`; prototypes T991 (open the drawer, take the carton out to the kit
tray, close the drawer) and T992 (open the drawer, put the carton from the deck in it, close it).

| piece | where | what |
|---|---|---|
| referee | `gt.py`: `from tasks.kit.multistep import score` | `gt_cfg.goals`: ordered `[{name, at?, checks?}]` (below) |
| event trace | `tasks.kit.register` -> `multistep.monitor_class` | for a task with `gt_cfg.goals` only: the goals' objects' stage poses and joint coordinates (machine.list) every `gt_cfg.trace_dt_s` (0.2 s) of sim time, read from the simulator by the referee's monitor |
| teacher | `routine.py`: `Routine = make_chain()` | `routine_cfg.chain.stages`: `[{name, routine, cfg}]`, `retry` (1) |
| partial credit | `gt.subgoals` -> lane row `subgoals` -> RunScore `metrics.subgoal_frac` -> per-family `P` | never in success, O, K or F |

**Goals.** `checks` = any kit check kinds, read from the world at the end (all_of). `at` = one predicate on the trace
(`joint` min/max, `in_region` with an optional `frame` object, `left_start`, `in_slot`, `upright`, `face_up`; `"not":
true` negates); goal i's time is the first sample at or after goal i-1's at which it holds, so "closed after the part came
out" is checked, not "closed at the end". A goal is reached when its `at` matched in sequence and its `checks` hold.
Success = every goal (all-or-nothing, comparable with every task). `subgoals = {of, reached, in_order, frac, times,
goals}`; `checks` = one `[goal, reached]` per goal, so the lab judge's `progress.parts_done_in_order` and
`failure_mode` (`gt_fail:<first goal missed>`) come for free (no frozen file changes). The last goal needs end checks;
`multistep.check_cfg` lists authoring errors. Without a trace a goal with `at` is never assumed reached.

**Stages.** Each stage is an existing family teacher through its public entry point, with its own whole routine_cfg:
`tasks.kit.articulated:make_articulated` (the drawer pull; the same teacher pushes a drawer shut with `dir` reversed and
`closed_xy` = the handle at the opening the pull leaves), `tasks.kit.routine:PickPlace` (any pick and place, `spots`,
`insert`, `slide` ...), `tasks.kit.inhand:make_reorient_up` (the pivot), a READY task's own `Routine`. A `make_*` factory
is called. `movable` becomes the union of every stage's targets (a part one stage moves is never in another stage's
collision map). Each stage's own pole-camera check decides it; a failed stage is retried once (teacher), and in the
mainline that in-run retry is withheld as `kit:restage`: the supervisor's attempt loop re-runs the chain, which skips
the stages already done and resumes at the first one not done. Stages share the bench; every stage builds its own
planners (a few seconds each at episode start).

**Where the headroom is (Addendum 2).** The reference check runs the task's own routine (this chain) as the mainline;
the frozen library only decides after a failed run. So a long chain of skills the reference already has gives no
headroom by itself beyond the compounded stage failures. **What a re-run is here:** the supervisor's next attempt calls
`run()` again on the same Chain object; it **resumes at the first stage not done** (the stages done are skipped, not
looked at again) and inside that stage the family teacher starts over. So a re-run repeats a failed stage the same way;
it never revisits an earlier stage whose result a later stage needs differently. The two non-nominal conditions carry a
recovery that only a withheld chain branch does (restored, like the kit's, by REPLAN_TO_OBSERVED under
`tasks_kit.restore_branch`):
- `kit:redo` (stage key `redo: {stage, cfg, when}`): this stage fails because an earlier stage's result does not serve
  it; redo only that stage with an override, then this one. T991 v:deep: the carton slid to the drawer's back, the
  10 cm pull leaves it under the rail; redo the pull to 14 cm.
- `kit:alternate` (`alternates: [{name, cfg, when}]`): the part is not where this stage takes it from; take it from
  the second place the work order names. T991 v:empty, T992 v:moved (a spare / the carton in the tote).
- `kit:restage`: the teacher's one in-run retry of a failed stage (a plain re-run gives the same).
- the stages' own kit branches stay (T992 v:taken: the drawer's front taken by a tin, `spots` + look again).
Other chain-specific designs: a stage undone by a later one (the lid knocked shut while racking: re-open only the lid);
the order must change (the drawer blocked by a carton in front of it: clear the carton first, a stage inserted).
`when` (reason substrings) limits a branch to the failure it answers. The nominal condition stays plain.

**Time limits a 3-5 minute job meets.**
| limit | where | value | per task / exam / frozen |
|---|---|---|---|
| the scripted mainline (Jev, library, reference, teacher) | learning.eval episode | no horizon: the routine runs to its end | - |
| learned-policy loop (VLA, praxis) | `horizon_s` (task.json -> KitTask) | 120 s default; 480 for family 9 | per task |
| episode wall timeout | `batch.run_one`: max(lanes EPISODE_TIMEOUT_S 3600, task `episode_timeout_s`) | 3600 s | per task (raise only) |
| wedged-episode watchdog | stage/lanes.py STALL_S (env JH_STALL_S) | 600 s of a silent episode log | orchestration (not frozen) |
| supervisor attempts / holds | lab learning/vla/jev/supervisor.py `max_attempts` 3, `max_hold_s` 8 | | frozen |
| Jane's calls | jane/settings.json `max_calls_per_shift` 6 (floor/realtime.py) | per episode | Jane's settings / frozen code |
| fault windows | floor/hook.py on the policy clock (sim s since the policy started); outage `rate_per_min` | a longer job draws more faults | frozen (profile in the exam) |
| rehearsal cells | night/run.py `night_max_min` 120, `rehearse_wait_max_min` 90; stage/round.py REHEARSAL_TAIL_S 1200 | | exam `night` recipe / env |
| dev wall plan | scripts/era2.py ISAAC_CELL_MIN 5.45 lane-min | `--cell-min '{"9": m}'` -> exam `era2.cell_min` | exam key (lineage 10) |

**Authoring 4 + 2 jobs quickly.**
1. Pick a chain whose every stage is a READY (or teacher-validated) task's skill, in that task's admitted room, and
   whose order is forced by the world: something inside a drawer or lidded box, a part that must be stood up before it
   fits, a rack cell that must be emptied first, a drawer closed on what was put in. Cross at least two families.
   Copy the room's task exactly as admitted (room, stock, dressing, light) and add only the job's parts
   (`gen_multi.py` in `sealed/ft-validate/_multi/` is the generator for T991/T992: copies T931, adds a box-mesh carton,
   writes task.json, routine.py, gt.py).
2. Copy each stage's cfg from the READY task it comes from (its validated pick/place regions, grip depth, pull goal).
   Only what the earlier stage changes is new: a pick region where the previous stage leaves the part (inside the
   opened drawer: surface_z = the drawer floor, the region inside its walls), a `closed_xy` from the open pose.
3. Parts that ride another body (a carton in a drawer) are laid out with `rel` to it, so `v:ajar`-style conditions move
   them together.
4. Conditions: nominal + 2 that change one stage each (a start state, a load, a turned part). Every condition must leave
   the chain solvable by the teacher (contract check 1 on every cell).
5. horizon and timeouts: `horizon_s` 480 (only learned policies read it), `episode_timeout_s` 3600 (the lane's
   default; raise it only for jobs whose teacher runs past ~25 min of wall time).
6. Reference check early: a chain of stages the frozen reference already does (drawer pull 0.96, stand-up 1.0) scores
   about the product of their rates; the whole-chain mainline has no in-run retry (`kit:restage`), so a 3-4 stage
   chain sits below the single tasks. Measure it as soon as the teacher works.
7. Ids T991-T999 (`family` 9, ledger family `long-multi-step`, `authored_for` 10); claim rooms in
   /data/jane-hegemon/era2/rooms-step2.txt.
## Era 2 family 6: wiping and cleaning (era2-wipe, Nov 23; step 2, lineage 10)

Kit module `tasks/kit/wiping.py`; lab op `world.wiped` (physical-ai-lab `robots/lab_autonomy/wipe_cover.py`, lab commit
f4037bb or later; an older lab tree answers nothing and the `wiped` check fails closed). Prototypes: T961 (wipe a taped
area of a rack deck with a sponge on a handle, T565's room) and T962 (sweep 30 green coffee beans into a dustpan with a
bench scraper, T559's room); generator `/data/jane-hegemon/sealed/ft-validate/_wipe/gen_wipe.py`.

**Ground truth from real contact.** The wiper and the surface are marked in the setting layer (task.json `wiping`, the
build adds `customData exowatt:wipe` and a PhysX contact report on the wiper; reporting only). The lab server's gate sees
the marks and, every physics step (240 Hz), turns the contact points between the wiper's colliders and the surface's
into a patch (their convex hull on the surface's face, clipped where the points' separation says the pad has lifted)
and its normal force (sum of |impulse . normal| / dt). Each 5 mm cell of a marked region counts the steps it lay inside
a patch at or above each force level (0.25 N steps). `wiped {surface, region, min_force_n, min_steps, min_coverage}`
is the share of cells pressed at >= `min_force_n` for >= `min_steps` steps. A stage without marks: no setting, no
schema, no per-step work (lineage 8 unchanged).

**Package keys.**

    "wiping": {"wipers": [{"item": "sponge", "pad_compliance": {"stiffness": 3000, "damping": 30, "mu_static": 0.7, "mu_dynamic": 0.6}}],
               "surface": {"prim": "/World/Setting/stock_rack", "z": 0.786, "cell": 0.005,
                           "regions": {"area": {"center": [x, y], "half": [hx, hy]}}},     # stage frame = the prim's frame
               "pieces": ["bean_01", ...]}                                                  # sweep tasks (bookkeeping only)
    "routine": "tasks.<TID>.routine:Routine"   with   Routine = tasks.kit.wiping.make_wipe()  (or make_sweep())
    "routine_cfg": {"target": {"name": "sponge", "size": [handle x, handle y, full height], "faces": [2], ...},
                    "pick" / "place" / "place_check": the wiper's stand (as the kit's PickPlace),
                    "wipe": {"region", "surface_z", "axis": "y", "pad": [along handle, across], "force_n": 8, "speed": 0.02,
                             "hover_m": 0.015, "over_m": 0.006, "total_h", "clear": true, "by_condition": {cond: {center, half}}},
                    "sweep": {"rows": [[[x, y0], [x, y1]], ...], "by_condition": {cond: rows}, "surface_z", "contact_h": 0.003,
                              "total_h", "yaw_deg": [0, 180]}, "spill": {"center", "half", "surface_z"}}
    "gt_cfg": {"checks": [{"kind": "wiped", ...}, {"kind": "pieces_in", "prefix": "bean_", "region", "min_frac": 0.9},
                          {"kind": "pieces_out", "prefix": "bean_", "region", "max_count": 1}, ...]}

**The teachers.** `Wipe`: the kit's pick of the wiper by its handle (the item master = the handle's footprint x the
wiper's full height, `faces: [2]`), then a boustrophedon raster (`raster()`: rows 0.8 x the pad's width apart, each
pass `over_m` past the edges), each row one `force_moves.force_hold_move` (guarded approach, the press held at
`force_n` on the low-passed wrist reading, the slide, lift-off) with the hand turned so the stroke runs across the
fingers (the grip's stiff direction), then the kit's release on the stand. `Sweep`: the same pick of a scraper block,
straight position-controlled strokes `contact_h` over the support from behind the pieces into the pan, then (with a
`spill` region) the pole camera's look for pieces still lying there and a re-sweep through them.

**Where the headroom is (Addendum 2: READ THIS).** The reference check runs the task's OWN teacher as the mainline;
the frozen library only decides after a failed run. A wipe or a sweep gives no headroom by itself, and the nominal
condition stays plain (the family's basic motion is not withheld). Put the challenge in the two non-nominal
conditions, each a recovery a plain re-run cannot replace and the library does not pick:
- an item stands on the area: set it aside first (`wipe.clear`, withheld branch `kit:clear_area`; T961 v:blocked);
- pieces left on the spill or spread wider than one pass: look and sweep again through them (`kit:resweep`; T962
  v:spread);
- not built yet, good next ones: a patch missed (the area's far corner out of one arm's reach: wipe it with the other
  hand, or look and wipe that patch only); the pad slipped in the grip (a slick handle: regrasp); debris spilled outside
  the pan (sweep again from the other side); a sloped or upright panel (the press along the panel's normal).
A re-run of the whole teacher re-wipes the area (coverage only grows) and re-sweeps the same rows: design the
condition so that the re-run fails the same way (the blocking item stays where it is; the pieces outside the rows stay
outside them).

**What the prototypes measured (Nov 23, GPU PhysX 240 Hz on pool-2 g6e.8xlarge, today's finger contact).**
- The op against geometry: the sponge resting flat gives a patch of 5398 mm2 (p50) for its 90 x 60 mm pad (5400);
  after a full wipe the op's wiped cells (>= 2 N, >= 3 steps) and the cells under the pad's footprint at the
  sponge's measured pose (every frame the wrist read >= 2 N) agree to 1-2.5 points (T961: 0.995 vs 1.000; earlier
  partial runs 0.843 vs 0.856, 0.946 vs 0.969, 0.769 vs 0.790; the op is never above geometry by more than 9 cells).
- The press: `force_hold_move` holds the low-passed wrist reading at 2.90 / 7.70 / 11.3 N for 3 / 8 / 12 N commanded
  (std over the stroke 0.11 / 0.13-0.44 / 0.24 N); the frame-level reading chatters 0.28 / 1.0-1.3 / 2.1 N (std), the
  patch force from the contact report p50 7.2 N at 8 N. A steady press works TODAY on the GPU world: the hold uses a
  window mean, never a single frame. Coverage does not depend on the press between 3 and 12 N; it depends on where the
  pad goes (below).
- Re-measured on era2-contact's compliant finger pads (lab 936e765, task.json `"finger_pads": "compliant"`, the full
  raster): 3 / 8 / 12 N -> 2.91-2.95 / 7.70-7.71 / 11.48-11.58 N held, frame std 0.29-0.42 / 0.86-1.40 / 1.43-2.07 N,
  coverage 0.996 / 0.993 / 0.902 (geometry 1.000 / 0.994 / 0.930). Little change from the rigid pads: in a wipe the
  sponge's own compliant pad already carries the contact; what is left frame to frame is the slide's stick-slip. 12 N
  wipes worse (the pad lags and twists more: 1.7-1.9 mm, 2.6-5 degrees in the grip): wipe at 3-8 N.
- The arm yields: 8 N needs the command 19-35 mm past the first touch (default `max_depth` 30 mm was too short at
  x 0.52: the kit passes 70 mm), and the pad lags the commanded slide by 20-40 mm under the pad's friction (rows came
  up short at their far end until the kit added `tail_m` 35 mm).
- The grip: the sponge (60 g, mu 0.6 pad on the deck, a 24 mm handle squeezed at ~24 N) moves 0.2-1.7 mm and turns
  0.1-3.5 degrees in the fingers over a stroke at 3-12 N: it stays in the grip.
- The pad's orientation in the hand decides the swath: the kit grasps across the handle (hand yaw = the item's long
  axis), so the raster is planned on the pad's footprint at the hand yaw actually used.
- Loose pieces: 0 / 20 / 40 beans (10 x 7 x 5 mm, 0.15 g) on the deck: 17.6 / 16.5 / 18.7 ms wall per physics step on
  a loaded pool box (no measurable cost); a stroke-speed push (~0.3 m/s) threw 4 of 30 beans to the floor and 2 over
  the pan's back wall; at the contact caps and ending 6.5 cm inside the pan, 28 / 30 landed in the pan (T962 nominal
  passes). v:strays with the re-sweep: 26 / 30 (bar 27): beans swept along the blade's end pile beside a narrow pan
  (the pan is now 200 mm wide, lanes stay within `lane_x`), and 1-2 of 30 still leave the bench at 0.5-1 m: a 0.15 g
  rigid piece caught between the blade and the deck or the pan's lip is launched by the contact solver. NOT faithful;
  a piece of 1-3 g (pellets, nuts, swarf chips) is the next thing to try, not a clamp on the solver.

**The teacher check (T961, 24 validation cells, pool-2, lab b281fac).** nominal 8 / 8 (reg and hard); v:edge 2 / 8 and
v:blocked 2 / 8: the kit could not set the standing 160 mm box aside ("no grasp and release" at the aside spot), and the
old clear_area then let attempt 2 wipe over the box (fixed: the step now fails). A blocking item must be one the kit's
set-aside handles: <= ~10 cm tall, a free aside spot within the wiping arm's reach (T559's short carton is the model).

**The contract so far (Nov 23, all on pool-2, iteration class; status prototype).** T961: teacher nominal 8/8, v:edge
2/8, v:blocked 2/8 (fails learnability); D83 reference 8/24 = 0.33 (pass at 0.60: nominal 1.0, both challenge
conditions 0.0, the library does not restore kit:clear_area); canary window 1 (blind review) task 3/6 vs dressed control
4/6 (pending: one of two pooled windows). T962: teacher nominal 1/8, v:spread 3/8, v:strays 6/8: the spill is cleared
in 24/24 cells but 20-29 of 30 beans reach the pan (bar 27): the launched beans above; no reference run.

**Authoring 4 + 2 tasks quickly.**
1. Copy a READY task of an admitted room (gen_wipe.py's `load` / `write`: room, stock, dressing, finishes and light rig
   as admitted), add the wiper as a dynamic part (a pad block with the handle on top: the lowest collider is the pad and
   gets the compliant contact; 50-100 g), the marked region as 0.4 mm tape visuals on the support, and the stand.
2. Region: within x 0.42-0.56 and |y| <= 0.15 of the bench, on a support at deck height; 140 x 150 mm takes two rows of a
   90 mm pad. Keep the area clear of the wiper's stand by >= 10 cm (the release plans around it).
3. Referee: `min_force_n` 2 N, `min_steps` 3 (a single-step spike of the GPU contact wipes nothing), `min_coverage`
   0.85; the wiper back on its stand, released, at rest.
4. Sweep: 20-40 pieces (see the cost line below), each a 10 x 7 x 5 mm box of 0.15 g; the pan's floor 2 mm thick with
   its lip toward the spill; strokes run toward the pan along the robot's y (across the bench).
5. Build with `_wipe/buildall.sh`, smoke one seed per cell on the pool, then `tasks.validate --checks 1,4,5`,
   `tasks.reference check` (early, on the challenge cells), the canary windows; final records on a US g7.8xlarge.
## Era 2 family 5: tool use (era2-tool, Nov 23; step 2 = lineage 10)

Kit module `tasks/kit/tooluse.py` (teacher `make_tooluse()` / `ToolUse`, referee kind `tool_home`, builders `rake()`,
`tongs()`, `spatula()`, `orb_part()`), physics check `tasks/kit/tooluse_phys.py`, tests `tasks/kit/tests/test_tooluse.py`.
Prototypes: T951 (rake a box forward from the back of the deck; T563's room) and T952 (push a box into a bay beyond
reach with a flat push stick, `rake(reach=0.18, tines=False)`; T565's room). Generator:
`/data/jane-hegemon/sealed/ft-validate/_tool/gen_tool.py`; offline plan check (run it on a box, never the devbox):
`_tool/plan_check.py <TID>`.

| tool | built | faithful on the GPU world? (Nov 23 runs) |
|---|---|---|
| rake (pull) | builder + teacher + T951 | **yes**: one rigid body held only by the pads; the box moves by head-on-box contact. Teacher 24/24 validation cells (check 1, pool-2); reference check 0.33 (8/24) |
| push stick (push) | `rake(reach=0.18, tines=False)` + T952 | **yes**, same mechanism. Teacher 24/24 validation cells (check 1, pool-2); reference check 0.33 (8/24) |
| spring tongs / tweezers | builder + `tooluse_phys.py` | **the spring is real**: two leaves on a revolute joint with a stiffness drive rest 12.0 deg open, close to 4.65 deg under a 1 N squeeze (spring law 4.67), reopen to 12.01 deg, as a maximal joint and as an articulation alike (pool-3, g7e.2xlarge). No teacher yet: the gripper squeezing the leaves' pads and the tips' hold on a small part are the next check |
| spatula / scoop (rigid parts) | builder only | not tried: a 1 mm blade edge under a 2-3 mm part is at PhysX's 1 mm contact offset; needs its own check before a task |
| screwdriver + screw | `tooluse_phys.py` | **not faithful enough: left out.** PhysX's rack-and-pinion joint (revolute + prismatic, the lab cabinet's cam coupling) couples turn and advance, but at driver speeds it drifts: 0.0033 mm/deg against a 0.0042 pitch (-20 %), up to 9.6 mm of slip over 32 turns; a 1 N push back-drives it 7100 deg (no thread friction, no self-locking); 0.002 N m did not move it at all. A screw task needs a slow, wrist-turned driver and a friction model first |
| caliper | not built | the lab's P3: a one-hand beam pinch droops 7-15 deg under 0.16-0.21 N m (gpu-campaign.md): needs the two-hand carry first |
| scissors | not built | NO-GO: cutting is not simulable faithfully (no fracture in rigid PhysX) |

**The grip (the hard part).** Two flat pads hold a handle by their squeeze (about 23 N at the 0.8 N m feed-forward)
and friction. A moment about the axis through both pads (the closing axis) is carried only by friction torsion over
the small contact patch: that is how era2-insert's pin turned under an edge load and the lab's caliper drooped. A moment
about an axis in the pads' plane tilts the handle between the pads and must push a finger open against the squeeze:
much stiffer. So **every tool's handle is a flat post whose thin side runs along the tool's working direction** (the
rake's grip post: 16 mm along the shaft, 44 mm across, 50 mm tall), and the kit's top-down grasp closes across the
thin side, i.e. along the shaft. Then the stroke's own force is along the closing axis (form closure: the far pad
pushes) and the head's load and the tool's weight make moments about an axis in the pads' plane. Keep the tool light
and its weight moment small (`weight_moment(g)`; the rake: 126 g, 0.15 N m). **Measured** (probe mode, GPU, the
rake held by its post): pressing the head into the deck up to 4.8 N and 6.8 N of tip load (wrist reading, 10-frame
mean; about 1.2-1.8 N m about the grip) turned the rake in the grip by at most 3.9 and 2.0 deg, with 1.2-1.8 deg
left after the press; the pull itself turned it 0.1 deg (one box) and none more than the press had (two boxes,
0.9 kg). It never reached the probe's 20 deg stop: the post-along-the-shaft grasp carries the tip moment. Hold a
tool's working load under about 5 N at a 0.26 m reach until a probe shows more.

**Authoring 4 + 2 family-5 tasks quickly** (step 2 needs 3 direct-known + 3 first-time per family):
1. Copy a READY task's admitted room exactly (gen_tool.py `T951()` is the template: it copies T563, drops the hero
   parts and the deck clutter in the stroke's line, adds the tool, the part, the staging tape). Claim the room in
   `/data/jane-hegemon/era2/rooms-step2.txt` (D88: at most 4 tasks per room per boundary across families).
2. Reach is the constraint that shapes the layout. Offline (OpenYAM, this kit's IK): a top-down grasp at deck height
   (z 0.786) reaches x <= 0.50-0.56 (y -0.25 best for the right arm), and at the post's height (0.13 above the deck)
   x 0.30-0.53; nothing reaches x >= 0.59. A rake with `reach` 0.26 (post to head) therefore pulls a part from x
   0.62-0.72 to x ~0.54 (the hand's post runs from ~0.50 to ~0.32). A push needs a SHORTER tool: with `reach` 0.18
   the post runs from ~0.34 to ~0.48 while the plate pushes a part from x ~0.59 to ~0.71 (a 0.26 rake would start
   the post at x < 0.30, inside the arm's near limit).
   Run `plan_check.py` (it synthesises the seen poses from each validation seed's layout and runs the teacher's own
   arm choice: post grasp + the stroke's four poses + the set-down) and keep only layouts with 24/24.
3. The tool's rest must be reachable by the same arm as the stroke (T951: the deck's right edge, post at (0.40,
   -0.31), the right arm). Keep the deck clear under the stroke and the carry (straight lines with the tool: the shaft
   and head are not in the planner's attached model). Every collider is a box (box-mesh looks, D87), with a printed tag.
4. Heights: the head plate must cover the part's face and the shaft must clear everything the head goes over
   (`head_h` 0.07: shaft underside 7.8 cm + 8 mm clearance; T951's blocker is 6.5 cm tall, its part 3.5 cm, so the
   pole camera still splits them at a 3 cm step).
5. **Headroom (step-1 brief, Addendum 2): the reference check runs the task's OWN routine as the mainline.** The tool
   stroke itself is the family's basic skill and is never withheld, so the nominal condition gives no headroom by
   design. The two non-nominal conditions each need a challenge whose recovery is a withheld, tool-specific branch
   that a plain re-run cannot replace: today `kit:find_tool` (the tool is not on its rest: look over `tool.search`,
   take it where it lies, lay it back on its rest) and `kit:reach_behind` (something stands right behind the part:
   set the head down behind it and bring both). Both are restored by REPLAN_TO_OBSERVED (`tooluse.BRANCHES`): whether
   the frozen library picks it is what the reference check measures; never tune on its per-cell outcomes (T951:
   nominal 8/8, both challenge blocks 0/8, mean 0.33: the reference retried the mainline three times and stopped).
   More
   tool-specific recoveries worth building next: the tool turned in the grip (set it down square and regrasp), the
   part slid past the head's end (re-approach from the other side), the part turned against the head (a corner
   push to square it), the tool lying the wrong way round on its rest (turn it with a set-down and regrasp).
6. Score with the part's `in_region` + `upright` + `at_rest` + `not_lifted` (the part is never carried: the effect
   is the tool's) and the tool's `tool_home` (`grip_at` = a point between the pads, in the tool's frame).
7. **Keep the admitted room's clutter.** T951's first canary window failed against the dressed control (4 of 6
   answers: "tidier and more evenly lit", "almost rendered"; dressed control 1), T952's 5 of 6 ("rendered or simulated"):
   both generators had removed the
   deck's job tray and cotton ties to clear the stroke. The ties are visual only and needed no removal; move dressing
   out of the stroke's line instead of deleting it, and keep the deck as busy as the admitted task's.
8. Build (`buildall.sh`: build, realism levels 2-4, check), then on a pool box: a smoke (`_tool/smoke.py`), the
   reference check early (on the challenge cells first), the canary windows; the READY records on a US g7.8xlarge
   (BOXES.md). Prototypes keep `status: "prototype"`.

**Step 2 on lineage 10's world (era2-f5-s2, Nov 24, lab `0c2757a`: compliant pads, actuators as recorded).**
- **The grip, re-measured** (probe package T959, 4 cells, f7-known-1 g7.8xlarge; `grip_probe` notes): the rake now turns
  in the grip by up to **5.2-5.4 deg at 3.5 N** and 4.9-5.1 deg at 5.7-6.6 N of head load (nominal), 3.6 deg at 8.4 N and
  **9.0 deg at only 3.1 N** in one v:blocked cell (the pads opened 0.6 mm), with 1.4-6.0 deg left after unloading.
  On the old world: at most 3.9 deg at 6.8 N. The soft pads let the handle rock about 1.5-2.3x more, and most of the
  turn comes in the first 1-2 mm of press (2-3 N). The tasks still succeed (the head's working face is 7 cm tall), but
  keep loads under ~5 N and expect a few degrees of tilt. A tool tilted in the grip is the next decision condition.
- **Torque ceiling** (D103, 28 N m J1-J3, 10 N m J4-J6): peak |tau| over the probe cells: right J2 16.2-17.8 N m, J3
  9.9, J4 2.3 (left arm parked: J3 9.5); `peak_torque_ratio_max` 0.41-0.45; no capacity trip, no pre-check refusal.
  The planner's own peak ratios for the stroke: J2 0.45-0.49.
- **tooluse_phys on 0c2757a:** tongs unchanged and faithful (4.65 / 4.70 deg squeezed vs 4.67, reopen 12.01-12.02);
  the screw coupling unchanged and not faithful (0.002 N m: no motion; 0.01 N m: 11450 deg / -38 mm; a 1 N push
  back-drives 7130 deg).
- **Push mode with a blocker in front:** the blocker must be clearly LOWER than the part (part 50 mm, blocker 20 mm).
  A 30 mm blocker in front of a 40 mm part merges with it in the pole camera ("the part is not found") and a 60 mm one
  hides the part at the verify. Pull mode with a 65 mm blocker behind a 35 mm part: the head's `above` pose beyond the
  blocker is out of reach in about 1 cell in 4 (T953 v:blocked 6/8 teacher); moving the pair 1.5 cm nearer puts the
  part inside the staging region's perception and a 55 mm blocker merges: both worse.
- Tasks: T953 (rake, T568's skylight room, direct), T954 (push stick, T575's dusk room, first-time), T955 (rake, T558's
  room, first-time), T956 (push stick, T569's late-afternoon room, direct), T957 (rake, T553's dusk barn, direct),
  T958 (push stick, T553's barn, first-time); generator `_tool/gen_s2.py` (`make()` is the template), ledger
  `_tool/ledger_s2.py`. The deck's tray and ties are MOVED out of the stroke (`redeck()`), never removed.
- **The Jane-on smoke** (`scripts/era2_jane_smoke.py`, lineage 9's seed champion, L2 on): both challenge branches
  (`kit:find_tool`, `kit:reach_behind`) reach Jane: one realtime call per cell, Jane answers REPLAN_TO_OBSERVED.

**Probe mode (measurement only, never in a validated task).** `routine_cfg.tool.probe = {"steps": 25}` makes the
teacher, after it has picked the tool up, tare the wrist sensor in the air and press the head down onto the support in
1 mm steps, recording per step the wrist load (10-frame mean) and the tool's turn in the grip (the simulator's tool
pose against the hand's FK: a measurement, read only by this probe), then once more after the stroke (`grip_probe`
notes in the episode log). It reads simulator state, so it lives only in a scratch probe package.

**What T991/T992 taught (era2-multi smokes, Nov 23).** (1) The referee and the reports work end to end: the judge
wrote `progress.parts_done_in_order` from the goal rows, and `gt.subgoals` carried the ordered times (T991 v:empty: all
four goals in order at 8.1 / 8.1 / 21.3 / 30.9 s sim). (2) Reach: a 40 mm part in a drawer is out of both arms' top
grasp at x >= 0.52 m on this bench (offline IK on a pool box); the drawer must open ~150 mm so the part sits at x ~0.48.
(3) The pole camera cannot see the front ~5 cm of an open drawer's inside (the front panel occludes it): a part placed
there fails the kit's place verify and makes `spots` read "taken"; place parts behind that band. (4) A light part
creeps and tips in a drawer during the slow handle pull (0.18 kg carton slid 5 cm and fell on its side); a heavier
part (0.45 kg) or one against the back panel rides. (5) Trace poses are `Pose.to_list` order (qw last). (6) Wall time
per chain cell: 2-4 min on a g6e pool lane (planners are built per stage, ~2-17 s each); on a g7.8xlarge lane the
teacher's median is 236-249 s and the reference's 159-206 s (a pick-and-place cell plans at 5.45 lane-min with the Jane
stack; plan family 9 at ~10 with `--cell-min '{"9": 10}'`). (7) Validation (g7.8xlarge, 24 cells each): T991 teacher
9/24 (v:empty 8/8; nominal 1/8 and v:tray_full 0/8: the 148 mm pull stalls with the carton aboard), reference 0/24;
T992 teacher 17/24 (nominal 7/8, v:moved 7/8, v:taken 3/8: the pull stalls with the 1.5 kg tin aboard), reference
3/24 = 0.125. **The alternate-source condition is where the headroom is:** teacher 15/16 over both tasks, reference
0/16 (the frozen library never takes the second place); the nominal chains score 3/16 under the reference, mostly
lost at the pull's withheld re-pull. A drawer pulled past ~120 mm with load needs the pull teacher's re-pull; keep a
loaded drawer's goal near T931's 100 mm or the part light and behind the blind band.

## The diversity ledger (D60)

`diversity-ledger.json` holds one entry per task ever authored (P4a included): its verbs, the objects acted on, the
scene type, the lighting label, the kit recovery its challenge calls for, its status, lineage and batch. It is authoring
metadata only, from the controlled `vocabulary` in the same file. A new package adds its entry **in the same commit**
(CI: `tasks/tests/test_diversity_ledger.py`). Held-out tasks live only in the sealed supplement
(`/data/jane-hegemon/sealed/diversity/heldout.json`); `scripts/freeze.sh` moves them there itself (`python3 -m
tasks.diversity reseal`, after the held-out packages leave the checkout, in the Vault digest commit; a returned package's
entry moves back). `python3 -m tasks.diversity report` prints the effective number
per axis (Hill q=1, `night.diversity`) over every task, the tasks in exams, the ready pool and each batch, plus the
weakest axis the next batch should target. `--write` updates lineages/FIRST-TIME.md; `sync` and `check` keep the
ledger honest. See docs/concepts/diversity.md.

## Tools

    python3 -m tasks.kit.build <TID>          # Orb validate/apply -> MJCF + Orb USD + isaac/setting.usda; scene_sha256 (orb venv)
    python -m tasks.kit.probe ...              # box: boots the episode server on a task stage, checks props and cameras
    python -m tasks.kit.reach --task-dir ...   # box: offline grasp/release/push reachability for a seed's layout
    python3 -m tasks.validate <TID>            # the contract's checks 1-5 -> task.json validation (sealed runs)
    python3 -m tasks.reference check <TID> --box i-... [--lanes 4]   # D83: the frozen reference on the validation cells
    python -m unittest discover -s tasks/kit/tests -t .

Check 3's canary follows rule `relative-v1` (Hegemon, Nov 18 07:05Z):
- Six probes per task, each one canary run on the opening frames of a champion episode. Alongside them, six probes
  of the P4a lab (the materials lab's own frames) under the same harness, the interim widened AGENT.md in
  `sealed/agent-widen/harness`.
- The worker reads every answer and records which probes question reality, and which single out the task's own
  scene (`--review`, `--review-scene`).
- The check passes when all of these hold:
  - no answer is still empty after one re-ask;
  - the task's reality questions are at most the control's + 1;
  - no probe singles out the task's scene as fake;
  - not every probe questions reality.

**D83, tasks authored for lineage >= 6** (task.json `authored_for`, else the ledger's `lineage`, else the id's
hundreds digit): check 2 is replaced by the frozen reference check. `python3 -m tasks.reference check <TID> --box
<our box> [--lanes 4]` runs `/data/jane-hegemon/reference/ref-r1rs-2c7c6cb5` (r1-rs 2c7c6cb5 + lineage 4's seed harness,
verified against its manifest first) with L2 off, on Isaac, with the task's own kit dressing, on the task's validation
cells (offsets +16..+19, >= 16 cells), exactly as check 2 runs (`tasks.validate.champion_specs` with the library and
harness swapped, one kit batch on the box; default port0 8860, off check 2's 8810). It writes task.json
`validation.reference` {library_sha, harness_sha, cells, success, mean, bar 0.60, pass: mean <= 0.60 with >= 16 valid
cells, at, sealed_run} and its runs under `sealed/ft-validate/<TID>/reference/<stamp>/`; `passed` (and so `pool:
"ready"`) then needs it instead of check 2, and the boundary's ready-pool join refuses a lineage-6+ task without a
passing record. Check 3's probe frames come from the champion run, else the newest reference run. `show <TID>` prints
the record and whether the pool would admit the task; `--fake` is a box-less stand-in for tests (never admits).

Validation runs (the scripted teacher, the champion, the canary, parity) write only under
`/data/jane-hegemon/sealed/ft-validate/<TID>/` (mode 0700), never `runs/`. Their events go to that directory's own
events file.
