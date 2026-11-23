# Authoring pouring and soft-deformable tasks (D99 families 2 and 4)

How to author a family-2 (pouring and scooping) or family-4 (soft and deformable) task on the kit's Era-2 support:
`tasks/kit/particles.py` (granular and liquid media, vessels, the pour teacher) and `tasks/kit/deformable.py` (cloth,
cables, rails and clips, the rail-cloth and cable-route teachers). The worked prototypes (era2-p-kit, Nov 23):

| task | family | what | room (copied from) |
|---|---|---|---|
| T921 | 2 | pour a whole-seed sample (granular) from a steel cup into a sample tub | spice importer's store (T561) |
| T922 | 2 | pour tea (liquid, the canaried surface look) from a glass tumbler into a beaker | tea merchant's blending room (T580) |
| T941 | 4 | take a hand towel off a rail and put it in a laundry tub | upholsterer's materials store (T563) |
| T942 | 4 | press an instrument lead into a cable clip | music shop back room (T525) |

The generator that wrote them is the model for new ones: `/data/jane-hegemon/sealed/ft-validate/_pkit/gen_pkit.py`
(copy an admitted room's READY task, drop its props, add yours, write task.json + scene.orb + routine.py + gt.py).
Lab side (already shipped): the lanes' server reads particles (`world.particles`) and cloth / cable chains
(`world.deformable`) itself, keeps the particle USD write-back on, and adds a thick floor under a spill.

## Hard rules (the feasibility verdict; docs/concepts/era2-particles-deformables.md)

- **Granular only, adhesion 0, cohesion 0.** 3 mm PBD solid grains. `particles.check_system` refuses any adhesion or
  cohesion: cohesive powder collapsed the bed and leaked through walls (a known gap). Media that read as 3-5 mm
  free-flowing grains: whole seed (coriander, mustard), lentils, pellets, beads, peppercorns. Never flour or sugar.
- **Liquid: tea only, on the canaried look.** A liquid task (`"system": {"kind": "liquid"}`) writes the root-layer key
  `exowatt:era2_look` (era2_looks.liquid_look) into its episode stage; the lab server (lab 687fe6d+,
  `robots/lab_autonomy/era2_look.py`) then renders era2-p-look's per-frame surface mesh. Use the canaried vessels
  (`vessels`: thin OmniGlass tumbler and beaker, `"glass": true`) and the slow path (lip 18 mm in, steps x 1.8).
  Jane does not read a mid-pour stream as liquid at 256 px: name the liquid in the order, frame the pour for the wrist
  camera, and never make success depend on her seeing the stream (the GT counts grams).
- **Cloth starts draped or hanging, never flat on the bench.** The OpenYAM's fine-tip fingers do not pick a corner off
  a flat bench (0 of 12). A towel over a rail or an edge is pinched from below and pulled (3 of 3; T941).
- **Cables: capsules on D6 joints, bends driven, no limits.** 10 mm links; EI sets the drive (EI / seg, per degree).
- **Box-mesh vessels and fixtures** (D87: box heroes only). `particles.tub_orb` writes an open box tub as 5 box
  colliders + box visuals; `deformable.rail_orb` / `clip_orb` write rails and clips. Round USD vessels
  (`particles.vessel_usd`: stave colliders + a lathe visual) exist but are not box heroes: do not use them for heroes.
- **Rooms:** an already-admitted room. Never the battery charging room, server/telecom rooms, the pharmacy store or
  any room on the contract's never-probe list.
- **Colours:** contrasting media (amber, red, green, black on white) and a contrasting vessel. Looks come from
  `tasks/kit/era2_looks.py` (GRANULAR, CLOTH, CABLE keys).
- **Margins:** particles are not bit-for-bit reproducible. Every particle check is a fraction or grams with room.

## task.json keys

```json
"family": 2,  "era": 2,  "authored_for": 11,  "pool": "prototype",  "status": "prototype",
"particles": {"system": {"kind": "granular", "spacing": 0.003, "iters": 16},
              "fills": [{"name": "coriander", "in": "seed_cup", "shape": "box", "half": [0.029, 0.029],
                         "z0": 0.003, "z1": 0.045, "bulk_density": 400.0, "look": "amber_pellets"}]},
"deformables": {"cloth": [{"name": "towel", "size": [0.24, 0.30], "cells": 24, "at": [x, y, z], "yaw_deg": 90,
                           "areal_density": 0.40, "thickness": 0.002, "young": 2.0e6, "look": "terry_green"}],
                "cables": [{"name": "lead", "path": [[-0.14, 0, 0.005], [0.14, 0, 0.005]], "length": 0.28,
                            "diameter": 0.009, "ei": 2.5e-4, "seg": 0.01, "mass_per_m": 0.09, "look": "pvc_orange"}]},
"layout": {"items": {"coriander": {"rel": "seed_cup", "at": [0, 0, <cup z>]},      // a fill rides on its vessel
                     "towel": {"at": [...], "yaw_deg": 90, "jitter_xy": [0.004, 0.006]},
                     "lead": {"at": [...], "yaw_deg": 0, "jitter_xy": [0.006, 0.006], "jitter_yaw_deg": 3}}}
```

- A fill's points are in its vessel's frame (origin = the tub's base centre); its layout item rides on the vessel
  (`"rel"`), so a moved or turned vessel carries its fill. Cloth and cable items place their Xform per seed.
- `tasks.kit.build` authors /World/Era2 (system, PBD material, fills, cloths, cables) only when the keys are there;
  `tasks.kit.stage` writes the per-seed `over "Era2"`. Every other task's files are byte-for-byte unchanged.

## GT checks (gt_cfg; tasks/kit/gt.py dispatches them; never put an `object` key on them)

| kind | keys | reads |
|---|---|---|
| `mass_in_vessel` | `vessel` (prop), `min_frac` or `min_g` | world.particles vessel region |
| `mass_delivered` | `region` ({"vessel"}, {"on", "above"}, {"box"}), `min_g` / `min_frac` | world.particles |
| `spill_below` | `regions` {name: region}, `max_frac` / `max_g`, `deck_z` (records where the spill lies) | outside every region |
| `cloth_in_region` | `cloth`, `region` {center, half, yaw_deg}, `min_frac` | world.deformable vertices |
| `draped_off` / `hung_on` | `cloth`, `rail` {center, half}, `band`, `max_n` / `min_n` | vertices on the rail top |
| `fold` | `cloth`, `direction`, `max_corner_mm`, `max_mirror_mm` | deformable_read.fold |
| `cable_seated` | `cable`, `slot` {center, half}, `min_links` | the chain's link centres |

Margins used: T921 >= 60 % in the tub and <= 25 % outside tub and cup; T922 >= 60 % of the tea in the beaker; T941 >= 60 % of the towel's vertices in the
tub and <= 3 vertices on the rail; T942 >= 2 link centres between the clip's posts (6 mm past their ends).

## The teachers (routine.py is two lines)

```python
from tasks.kit.particles import make_pour            # or deformable.make_rail_cloth / make_cable_route
Routine = make_pour()
```

- **Pour** (`routine_cfg.pour`): the pole camera finds both rims (a known footprint and height, `target.size` and
  `pour.target_size`; the receiving vessel's look ignores the source); round vessels take `source_round` /
  `target_round`; the arm grips the source across its walls with the force close, lifts, carries its lip
  `lip_in` inside the target's near rim, tilts about the lip in `step_deg` steps to `tilt_deg` with `pauses`, holds,
  tilts back, sets it down and lets go. Grains need 150 degrees (their friction angle is about 40 degrees; water poured
  at 120). The pour runs square to the source wall nearest the target (a pour over a corner throws the stream sideways).
- **Rail cloth** (`routine_cfg.cloth`): the towel's free edge from its colour along the rail top (`dominant` channel),
  the pinch `in` m from it and `up` m over the taught bottom (`bottom_z`), from under the edge; a miss (the jaws close
  past -2.8 mm) re-perceives and pinches again 2 cm higher (regrasp); pull along the rail off its free end (`pull`),
  carry over the tub, lower, `sweep` to lay it in, let go.
- **Cable route** (`routine_cfg.cable`): the lead's line from the pole camera near `grasp_x` (widened look when it is
  not there), the nearer arm grips it top-down, lifts 4 cm, turns it square to the slot (`reorient`), carries the
  section `ahead` m in front of the fingers over the slot, lowers, lets go.
- Branches the mainline withholds (the reference and Jane meet them as decisions): `look_again`, `regrasp`, and
  `reorient` (cable). Author each variant's challenge so that it needs one of them.


## Where the headroom comes from (Hegemon's Addendum 2; read before you write conditions)

The D83 reference check runs **the task's own routine as the mainline**: the frozen library only decides what to do
after a failed run. So a new teacher, a new family or a hard-looking motion gives no headroom by itself: the
reference executes it. The nominal condition stays plain (the family's basic skill must be in train). Each of the two
non-nominal conditions needs a recovery that is a **withheld branch** of the teacher, that **a plain re-run cannot
replace**, and that the frozen library does not pick. Family-specific where possible.

- **A pour cannot be plainly re-run.** What a re-run does depends on where the medium went:
  - *spilled* (the pour went beside the target): the re-run finds an empty source and pours nothing; the spill
    stays. So any condition whose mainline pour misses is lost for good (T921 / T922 v:far: the target stands partly
    beyond its usual place; the mainline's partial view puts the lip outside it; `look_again` sees the whole rim
    first).
  - *landed short* (the medium stayed in the source): the routine itself reports success (it tilted as taught), so
    no run fails and the library is never asked; and a re-run would pour again at the same tilt, where a medium held
    by its friction angle stays again. T921: the taught tilt is 100 degrees (free-flowing mustard seed, grain friction
    0.35, leaves the cup); in v:short the sample is red lentils (friction 0.7 x 1.2) and much of it stays in the cup at
    100 degrees (at 120 degrees lentils poured 89 %: the challenge is in the taught tilt, not in the medium alone). The
    teacher, still holding the cup after the taught pour, tilts it again to 150 degrees for what stayed in it
    (`kit:repour`, restored in the mainline only by RETRY_STAGE). The gate is "always" (`pour.repour`): the pole camera
    cannot see a deep cup's floor, and in Isaac 6.2 the PBD grains' weight reaches the wrist force reading only in part
    (+0.08 N for +14 g of seed; a 0.12 N drop for 80 g poured), so `"repour": "weigh"` is logged, not trusted.
- **Scoop:** "the scoop came up light -> scoop again from the deeper side" (a re-run scoops the same shallow side).
- **Cloth:** "the cloth slipped off the rail -> re-drape before the fold"; a missed pinch is re-tried 2 cm deeper
  and higher (`regrasp`), which a re-run (the same pinch) does not do.
- **Cable:** T942 v:skewed: the lead lies 15 degrees off the slot; the teacher squares it to the slot as it carries
  it (`kit:reorient`); the mainline (and a re-run) carries it at its own angle onto the clip's post.
- Do not withhold the family's basic motion. Run the reference on the challenge cells early; never tune on its
  per-cell outcomes. Bars: first-time <= 0.60, direct-known <= 0.90.

## Three more tasks per family (recipes)

Family 2 (granular; each a copy of T921 with another room, medium and vessels):
1. Dose lentils from a scoop-cup into a weigh boat on a balance pan (`mass_delivered` with `{"on": pan, "above": 0.04}`).
2. Pour peppercorns (black_granules) into a white jar with a narrow mouth (a smaller target; `lip_in` = half the mouth).
3. Pour beads (green_beads) from a tub into a tray already holding some (`min_g` over the tray's start mass).

Family 4 (cloth and cable; copies of T941 / T942):
1. Hang the towel on the rail (`hung_on`): start draped over a tub's edge, pinch it from below, carry, lower over the rail.
2. Take a dust cloth (cotton_grey) off a hook rail into a bin (the T941 teacher; a different rail height).
3. Route a lead through two clips in a row (two `cable_seated` checks; `ahead` per clip).

For each: build (`python3 -m tasks.kit.build <TID>`, then the realism levels to 4), run tasks/validate.py checks
1, 4, 5 (the teacher at 1.0 on every cell), the D83 reference check, and two canary windows; add the ledger entry
(`family`: "pouring-scooping" or "soft-deformable").

## Prototype status (era2-p-kit, Nov 23 ~22:10Z; one g7.8xlarge, i-0958755e4a7345a8f, lab 687fe6d)

| task | teacher, reg seeds (latest smokes) | D83 reference (24 cells) | canary |
|---|---|---|---|
| T942 lead into a clip | nominal 2/2, v:far 2/2, v:skewed 1/2 (smoke d); the 24-cell check 1 runs | **0.42, pass** (nominal 1.0, v:far 0.0, v:skewed 0.25) | W1 pass (T 3/6 vs dressed 3/6, control C1 21:54Z, blind review); W2 from 22:36Z |
| T921 seed pour | nominal 0.94, v:short 0.96 (lentils, repour), v:far 0.48 (joint 2 thermal trip on the far repour; holds shortened, not re-run) | not run | not run |
| T941 towel off a rail | nominal 1.0, v:low 0.80, v:slid 0.31 (smoke e) | not run | not run |
| T922 tea pour | 1 of 3: 97 g of 150 in the beaker from y 0.06; at y -0.02 the right arm's approach tripped joint 2/3 capacity (tumbler moved; not re-run) | not run | not run |

T941's two conditions (a longer pull, a lower hang) are generic: they give no headroom under Addendum 2 (the
reference runs the routine itself). Its next design: v:slipped (the towel slid off the rail's end onto the deck: re-drape
it over the rail, then take it off) or a pinch that misses at the taught height (`regrasp`).
