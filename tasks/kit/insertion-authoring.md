# Authoring insertion tasks (D99 family 1)

How to author a tight-fit task on the kit's insertion support (`tasks/kit/insertion.py`, `insertion_routine.py`).
T911 (a square pin in an assembly jig's bore) is the worked prototype. Screws are step 2's (a helical joint, with
tool use).

## What is faithful, and what is not yet

- **Faithful in Isaac (the lanes' GPU PhysX).** Every fit is a rectangular part in a rectangular hole whose walls are
  exact box colliders. The 45-degree lead-in is made of boxes too. Part and fixture get contactOffset 1 mm,
  restOffset 0, and CCD on the part.
- **The check** (`python -m tasks.kit.insertion_phys` on a box; Nov 23, run 3) uses the lab's own PhysicsScene.
  Presses ramp up over 0.5 s, like a hand.
  - Pegs at +0.5, +0.2 and +0.1 mm clearance reach full depth (25.000 mm).
  - Pegs at −0.1, −0.2 and −0.5 mm stop on the lead-in (1.95, 1.90 and 1.75 mm) under 5–50 N.
  - Connector (+0.4 mm → 16.013; −0.5 mm under 20 N → 1.256) and busbar (+0.6 mm → 10.000; −0.5 mm → 1.266) also
    behave.
  - The 2 mm lead-in captures a peg started 1.0 or 1.8 mm off the axis. A sharp edge, or 3 mm off, does not.
- **Not faithful: slams.** A part that hits the lead-in at about 1 m/s (full force across a 2 mm gap) can pass a
  −0.5 mm fit: 3.7 mm with a 157 g peg at 50 N.
  - CCD fixes the 12 g connector, but not the peg.
  - The teacher's in-contact moves run at the contact caps, far below that speed. Never author a condition that
    throws a part at a fit.
- **Not faithful: MuJoCo.** The repo's contact model passes every press case but not the slams. Small interference
  creeps: −0.1 and −0.2 mm under 20 N reach 2.8 mm and are still sinking at 0.12 mm/s after 3.5 s. A square pin
  also sits 2 degrees turned in a 0.5 mm bore, where only 1.4 degrees fits. Route family 1 to Isaac only. The
  MuJoCo parity gate fails it.
- **Force.** Wrist force/torque sensing and the guarded move / spiral search landed in physical-ai-lab eb78b70
  (`lab_autonomy.force_moves`; docs/concepts/touch.md). `fit.force: true` switches the teacher to them
  (`InsertFit.force_insert`); `insertion.FORCE["recommended"]` is the configuration measured below. Two things make it
  work on the GPU world (era2-contact, Nov 23):
  - **Compliant finger pads** (lab 936e765, task.json `"finger_pads": "compliant"`): the vendor's rigid pads bounce,
    so the wrist reading swung 2-5 N per frame; compliant pads bring it to ~1 N (touch.md has the table).
  - **The controls layer** (lab a205e38): stop on the low-passed reading for 3 frames in a row (5 N), lift the part
    16 mm clear before the tare, squeeze at 1.6 N*m, grip 38 mm down, spiral at 4 N out to 6.5 mm. (The "~9 mm lower in
    the pads" was the 1.6 N*m second squeeze letting go of the part for ~0.1 s, not the pads: lab 8c6d763 fixes the
    close, on with the compliant pads in the lab branch pads-default; docs/concepts/touch.md, "The part in the pads".)
  GPU results on T911's jig (6 tries per cell): from a 2 mm miss 12/12 seated (0.5 and 0.2 mm clearance), 3 mm 11/12,
  4.5 mm 5/12 (the spiral never sinks; the loose release then leaves the pin on the jig top, where it falls over); the
  hard-profile wrist faults change nothing (3/6 at 4.5 mm); no false stop in free air, no 60 N stop. The tilt option
  still "finds" a hole on its own (its lean sinks the hand ~2 mm): do not use it yet.
  Keep `fit.force` off in a task until Hegemon admits force-searched fits (D99 note 5: not in step 1).
- **What the teacher needs** (learned on T911; all in `InsertFit`):
  - The pole camera splits a 20 mm top face into blobs, so they are merged.
  - It reads the yaw of a pin turned ~40 degrees 4–47 degrees off, so a wrist-camera look from straight above
    refines the centre and the yaw.
  - A grasp that closed on nothing is caught (the force close's target is the floor).
  - The release turns the hand at most half the symmetry. After a 130–180 degree turn the right arm stopped 5–7 mm
    short.
  - The arm's 3–4 mm steady error under load is read from the measured joints and commanded away.
  - The part is let go loosely, 2.5 mm into the lead-in. Let go with a fully open hand, a 50 mm pin tipped over.

## The recipe

1. **Room.** Use an admitted room with a free slot (D88: at most 4 per room per boundary). Do not add a light.
   - The electrical stores cage at night carries procedural metal parts: night light hides their shapes.
   - Keep box-mesh looks for the part: a pin, a plug body or a bar are all boxes.
2. **The fixture is static, in a setting part.** Generate its lines with
   `insertion.orb_socket(Fit(...), mouth_xyz, colour, yaw_deg)` and paste them into the `part`.
   - A wide `wall` (20–30 mm) makes a solid jig block.
   - A `chamfer` of 2–3 mm is the lead-in that absorbs the perception and arm error (about 1.5 mm measured).
   - Add visual-only detail around it: bolt heads, a label plate, an index mark.
3. **The part is a dynamic `part`.**
   - Its collision box is exactly `Fit.part`. The part must stand on its insertion end, `faces: [2]`.
   - For a variant that changes the fit, author a second prop (an oversize part) and swap it in the condition's
     layout with `absent`. Name it in `routine_cfg.fit.targets` and give it its own `inserted` check.
4. **task.json.**
   - Identity: `"family": 1`, `"authored_for": <lineage>`, and `"status": "prototype"` until the full contract passes.
   - Physics: `"insertion": {"items": [part(s), fixture part]}`. This is the build hook that authors the offsets and
     CCD.
   - Regions:
     - `routine_cfg.place`: centre = the mouth, `surface_z` = the mouth's z, `drop_clear` = `approach_m`, and
       `item_yaw_deg` = the fit's symmetry (`[0, 90]` square, `[0]` rectangular).
     - `routine_cfg.fit`: the Fit block plus `mouth`.
   - Perception: `hm_res: 0.002` and `top_band: 0.004` for parts under 25 mm.
   - Ground truth: `gt_cfg` uses `kind: "inserted"` (seated within 1 mm of full depth, the axis within the
     clearance + 0.5 mm, tilt ≤ 2°, yaw ≤ 3°) + `at_rest` + `released`, and `gt.py` imports `tasks.kit.insertion.score`.
5. **Build:** `python3 -m tasks.kit.build <TID>`, then `realism.build`, `realism.level3` and `realism.level4`.
   `tasks/kit/tests/test_insertion.py` checks that only insertion tasks carry the offsets.
6. **Before the teacher run,** drop the part into the built MJCF (`build/mujoco/scene.xml`) aligned and 2 mm off.
   This catches a wrong mouth height or chamfer direction in seconds. MuJoCo is a geometry check here, not a verdict.
7. **Validate:**
   - `python3 -m tasks.validate <TID> --checks 1,4,5`;
   - `python3 -m tasks.reference check <TID>`;
   - `--checks 3` (two D86 windows).
   - Tolerances are 0.1–0.5 mm. Read the per-cell `_fit` numbers in the sealed results (depth, lateral, tilt, yaw),
     not just pass/fail.

## Keyed fits (T912, T913; era2-f1-known, Nov 23)

- **A real key.** `fit.key = {end, y, w, t, z0, clear, mark_rgb}`: a rib on one END face of the part (`t` proud, `w`
  wide, `y` off the centre line, from `z0` above the leading face to the top) and a keyway notch in that end wall of
  the socket (`insertion.key_rib_box`, `_keyway`; exact boxes, no visual-only key). Turned 180 degrees the rib stands
  on the wall top and the part stops tilted ~12 mm in (MuJoCo drop and Isaac smokes): it goes in one way only. GT
  yaw is then modulo 360 (`symmetry_deg` defaults to 360 for a keyed fit). Start the rib 5-6 mm above the leading face,
  so the lead-in centres the body before the rib reaches the notch; give the notch 1.2 mm clearance.
- **Reading the key.** Paint the key end's top (`mark_rgb`, a latch or a painted lug) and the teacher reads which end
  carries it on the wrist camera's 1 mm top face (kit `top_end`). Checking it is the look-again branch, withheld in
  the mainline (which takes the part to stand the usual way round): v:flipped is the challenge. The seen top face
  includes the rib, so the grasp centre is moved half a rib back (`key.centre_shift`, default on).
- **Turning end for end doubles any grasp offset.** The arm's steady error at the grasp (2-3 mm short in x at the
  deck) sits in the hand as an offset along the pads; turned 180 degrees it arrives at the hole on the other side:
  2.3-4 mm off, past a 1.5 mm lead-in. `InsertFit.at_grasp` corrects it before the fingers close (proprioception, as
  over the hole; `fit.grasp_correct`, default on for keyed fits; the kit hook `PickPlace.at_grasp` is a no-op).
- **Light parts slide in the GPU grip.** A 14 g nylon plug moved 3-5 mm along the pads during a 4 mm held descent
  (finger-pad chatter) and never seated; 0.12-0.19 kg metal parts held still. Author parts of 0.1 kg or more.
- **Where the headroom is (Addendum 2).** The reference runs the task's own routine; a keyed fit is not hard for it by
  itself. v:flipped is: the mainline puts the key the wrong way, the part wedges on the socket's rim, and a re-run
  cannot find it at the pick spot.

## Three more tasks (designs; the reach and the fit numbers to start from)

| | part / fixture | fit | conditions (recovery) | room |
|---|---|---|---|---|
| A | plug connector body, 30 × 12 × 28 mm nylon (11.6 g, in a white printed carton sleeve for looks), into its shroud on a terminal panel | `insertion.CONNECTOR`: +0.4 mm, 16 mm deep, 1.5 mm lead-in, `symmetry_deg` 180 | nominal; v:flipped: the plug stands keyed the wrong way round, so turn it 180° before it goes in. A visual key rib and the `item_yaw_deg: [0]` release do this, with no extra collider. v:tight: −0.1 mm on one axis (press, `force` cell) | electrical stores cage at night (its next slot) |
| B | copper busbar, 80 × 4 × 15 mm, on edge into a slotted support comb | `insertion.BUSBAR`: +1.2 mm along, +0.6 mm across the slot, 10 mm deep, 1.5 mm lead-in | nominal; v:misaligned: the bar lies turned 30°; v:second-bar: one bar already seated in the comb's first slot, so use the next (the `spots` pattern) | a workshop or plant room already admitted; the bar's 4 mm top face needs `MIN_MINOR` 0.004 and a wrist look (the pole camera's 2 mm cells see 2 of them) |
| C | the T911 pin into a two-bore jig: a 20 mm bore and a 16 mm bore, pins of both sizes on the deck | two `orb_socket` calls in one part, two `fit` blocks (`steps`) | nominal (both pins); v:swapped: the pins stand in each other's places, so the size decides, not the place. Recovery: look_again on the pin's top-face size | kitting table on an assembly floor (marginal room: one task) |

For each: check the reach of the pick and of the mouth offline first (`python -m tasks.kit.reach`). T474 and T911's
mouth at (0.42, −0.34) is reached by the right arm. Run the teacher on 2 cells before the full 24.

## The delivered-load read-back (THE read-back for the APPLIED-LOAD CHECK (b))

Every force or torque a probe row reports as applied is the load the body RECEIVED, measured per physics step, never
the command, the target or a drive's cap (overseer 13:19Z / 13:44Z Nov 29). The kit has one shared read-back for it:
`tasks/kit/delivered.py`. Use it; do not write your own.

- **What it measures.** For each named body, after every PhysX step, the momentum balance:
  `F_ext = m (v_k - v_(k-1)) / h - (contact impulses) / h - m g`, and
  `tau_ext = ((I w)_k - (I w)_(k-1)) / h - sum (x - c) x J / h` about the centre of mass, world (stage) axes.
  - Velocities are the solver's written-back ones (omni.physics.tensors view, after `fetch_results`; GPU or CPU).
  - Contacts are PhysX's full report: normal points and friction anchors, no threshold.
  - `h` is the scene's step, so it works at any `timeStepsPerSecond`.
  - An articulation link's incoming joint force is removed too. A load applied through an articulation DOF is read on
    the drive side: PhysX's projected joint force of that DOF (`drives=`).
  - What is left is the delivered load: PhysxForceAPI forces, maximal-joint drives (a D6 or revolute to the room), and
    the hand's push when you name the hand's bodies (`hand=` / `--delivered-hand`). Hand contacts are not subtracted.
    They are summed apart (`hand_force`), and the phase says "hand force included".
- **Per phase.** Call `phase(name, stated={body: {"force": [..], "torque": [..]}})` with the load the row states.
  - `sustained` is the per-component median after a 20 ms settle window. `peak` is the largest magnitude, signed.
  - `delivered_ratio` is reported for every stated component of at least 1 N or 0.05 N m.
  - `delivered_fault`: some ratio under 0.90. The row is void (an apparatus fault), never a pass.
  - `delivered_over`: some ratio over 1.10. Relabel the row with its delivered load.
  - `delivered_unreliable` (with `unreliable_reasons`): the read failed its own `self_check`. This outranks the fault:
    the ratio is null (the raw value is kept in `ratio_unreliable`), and there is no fault and no over. The row is void
    as delivered-load evidence. The checks:
    - a truncated contact report;
    - absent friction anchors (`anchor_misses`);
    - a loaded contact header without any anchor;
    - the known-load balance. On a body that no maximal joint can load along a component, the delivered load must equal
      its PhysxForceAPI load within max(2 %, 0.05 N / 0.01 N m). A single joint's r x F is accounted for.
  - On the bottle probe's hull-thread closures, PhysX's report gave N x the contact force (N = 4-13, set scene-wide):
    unreliable (`l12-world/delivered2.md`).
  - `joint_notes`: a damping-only maximal-joint drive with c h / m (or I) > 0.1 is solver-stiff. It takes load from a
    still body: the padlock key's D6 twist damping of 0.01 N m s/rad took 56 % of a 3 N m torque at 720 Hz and 33 % at
    1920 Hz. The read is true (a fault, not unreliable). Zero the damping with the stiffness for a force-API turn.
- **Probe that steps PhysX itself** (the `*_phys.py` style):

  ```python
  from tasks.kit import delivered as D
  D.add_args(ap)                                   # --delivered BODY[,BODY] --delivered-hand PREFIX[,..]
  dl = D.from_args(a, stage)                       # None without --delivered
  dl.prepare()                                     # before attach_stage (contact report schema; physics unchanged)
  simi.attach_stage(stage_id)
  dl.phase("press", stated={"/World/part": {"force": [0, 0, -20]}})
  for k in range(n):
      simi.simulate(h, k * h); simi.fetch_results()
      dl.step()                                    # FIRST contact-report read of the step (friction anchors)
  row["delivered"] = dl.block()                    # rows.jsonl: the row's `delivered` block
  ```

  `dl.step()` must be the step's first `get_full_contact_report` read. PhysX fills the friction anchors only for that
  read. Misses are counted in `anchor_misses`. A rig that subclasses the lab server's `LabIsaacBackend` calls it
  first in `_after_step`.
- **Sleeping bodies.** PhysX puts a body at rest to sleep: it is not simulated and reports no contact. Those steps are
  counted (`asleep_steps`), not read. A stated load whose window is all asleep has no reading, which is a fault. To
  read a resting body under load, author `physxRigidBody:sleepThreshold = 0` on it in the probe stage.
- **Probe on the lab server** (`tasks/kit/probe.py`, or any rig started through `learning.eval.batch.Server`):
  `python -m tasks.kit.probe ... --delivered pin[,other]`. Names are prop names or prim paths. The server is started
  through `tasks/kit/delivered_serve.py`: the lab's own server script, with the recorder after every step and the
  op `kit.delivered`. The wrist F/T still gets the step's friction anchors. A rig drives phases with
  `delivered_serve.query(bench, action="phase", name=..., stated=...)` and reads
  `query(bench, action="block")`. probe.py records its 2 s settle as one phase with no stated load, in `probe.json`
  and `rows.jsonl`.
- **Validated** (`python -m tasks.kit.delivered_phys`, lab cd693aa PhysicsScene; `l12-world/delivered.md`):
  - Free bodies under a PhysxForceAPI step (20 N and 3 N on 0.1 kg and 0.05 kg, 0.1 N m) read ratio 1.000 at 240,
    480 and 1920 Hz.
  - A resting block reads F_ext 0 while the contacts carry m g. Pressed and pushed sideways, the friction anchors carry
    the side load.
  - A room-anchored 3 N m turn drive whose holder yields delivers 0.003-0.2 N m: `delivered_fault`. The same drive
    against a stop delivers 3.00 N m.
- **The contact tally** is `tasks/kit/contact_tally.pair_tally`: stdlib only, every point and anchor counted once.
  The lab's wrist F/T can use the same file.
- **Not a read-back:** a PhysxForceAPI attribute, a drive's target or maxForce, a lag measured in a frame that moves.
