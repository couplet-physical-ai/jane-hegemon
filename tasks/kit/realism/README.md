# Kit realism (`tasks/kit/realism/`)

The visual layers that bring a kit task's setting up to a real workroom. Each level is a render-only USD layer over the
one below, pinned by sha256 in task.json `scene_sha256`, and enters an exam only under its own dressing key
(`tasks_kit.dressing`, the value recorded in task.json `realism.l<N>_key`). A key is a hash over the code (and assets)
that make the layer: any change is a new key, and an existing task's layers and `scene_sha256` never move.

| level | module | key | what it adds |
|---|---|---|---|
| 2 | `__init__.py`, `build.py` (D55) | - (sha pin) | worn CC0 photo materials on large setting surfaces, room services, shelving and stock, out of reach |
| 3 | `level3.py` (D66) | `kit3-…` | rounded edges, edge wear and grime bands on the setting outside work regions, printed labels |
| 4 | `level4.py` | `kit4-…` | the room's image-based light and RTX settings, photographed carton meshes for cartons |
| 5, 6 | `level5.py`, `level6.py` (D79, D87) | `kit5-…`, `kit6-…` | experiments (authored heroes); not used by lineages 8-9 |
| 7 | `level7.py` (D99 notes 10-11) | `kit7-…` | **lineage 10:** worn, finished objects for every object the kit builds |
| 8 | `level8.py` (D99 note 20) | `kit8-…` | level 7 seen through the sensor's linear response instead of Kit's ACES film curve (candidate; no exam) |

## Level 7: worn, finished objects (lineage 10)

Levels 2 and 3 leave every object the robot works with, and every setting prim inside a work region, with the kit's
own flat material and machine-sharp box edges; level 4 replaces only cartons by photographed cartons. So every object
the kit builds that is not a carton (pins, inserts, jaws, plugs, drawers, cabinets, vials, racks, jigs, trays, tools)
was a perfect, evenly coloured solid. Over the canary log's 158 tasks, non-box heroes failed the realism canary about
twice as often as boxes in lit rooms. Level 7 goes over level 4 (level 4 unchanged) and gives every such object what a
real one has. Each rule is what a real part or bench is like, never tuned on a canary or its judge:

1. **A real material at the part's own scale.** Every collider-free visual under `/World/Props` or `/World/Setting`
   still bound to a kit material gets the photo-scanned CC0 material of its kind (brushed or stainless steel, powder
   coat, moulded plastic, rubber, timber, board, cloth: level 2's ambientCG maps, which carry handling wear), laid on
   the part in metres at a part's tile size (0.12-0.4 m per tile) with its own offset per part. **The mean colour of
   every face stays the part's own colour** (what the routine tells parts apart by is unchanged); roughness varies
   around the part's own; metallic is kept. Real reason: real parts are made of a material with a surface texture,
   tool marks, scratches and fingerprints; no two copies are identical.
2. **Rounded, worn edges.** Machined edges are deburred, mouldings have radii, sheet metal is folded: every box-shaped
   part is re-meshed (render mesh only) with an edge radius of 12 % of its smallest side, 0.4-2 mm, with smooth normals.
   The rounded edge is where handling wears a finish: paint and plastic go duller and toward grey, bare metal is
   burnished. Setting prims inside a work region (a bench top, a fixture plate) get level 3's own rounded, worn edges
   and grime bands, which level 3 leaves out of work regions.
3. **Dirt where it collects.** Faces at least 8 cm wide get two darker bands along every edge (x 0.85 within 3 % of
   the face's middle side, x 0.93 within 10 %): grime collects at edges, corners and seams of fixtures and cabinets.
4. **Markings where real parts have them.** Fixtures, housings, cases and cabinets carry a printed part or asset label
   (part number, lot, barcode) on one side face; bare small parts (largest side under 60 mm) do not.
5. **The paperwork of the work.** Every work surface gets one printed pick or parts sheet and one or two strips of
   marked painter's tape lying flat on it, outside every work region grown by 6 cm: a bench in use carries the paper
   and tape of the jobs done at it.
6. **Visual only, deterministic.** Only render geometry, texture coordinates, GeomSubsets, material bindings and
   render-only flat meshes are authored; no collider, rigid body, mass, joint, physics material or transform changes
   (`python3 -m tasks.kit.realism.level7 <TID> --check` proves it on the composed level-4 vs level-7 stacks). Every
   choice is a function of the prim path and the part's own properties: the same build gives the same bytes. The grey
   card is never changed.

A task selects level 7 with `"dressing_level": 7`: `python3 -m tasks.kit.realism.level7 <TID> --select` writes
`isaac/realism7.usda` (+ `isaac/realism7/*.jpg`), pins `scene_sha256.realism7` and records `realism.l7_key`.
`tasks.kit.stage` sublayers it over `realism4.usda` only when the episode's kit params carry that key. A level-2 task
needs levels 3 and 4 built first (`python3 -m tasks.kit.realism.level3 <TID>`, `... .level4 <TID>`).

## Level 8: the sensor's response (D99 note 20, candidate)

Level 8 adds no layer: it is level 7's scene with one root render setting, `rtx:post:tonemap:op` 6 -> 1. lab-world
tone-maps every camera with Kit's ACES filmic operator, which lifts middle grey by about 0.6 stop and rolls highlights
off (scene-linear 1.0 -> 8-bit 233, 2.0 -> 247), so our frames almost never clip; a CMOS sensor is linear to
saturation, and the camera's own curve comes afterwards from the camera model (veil/camera3.py). On real footage of
the same arm pair and camera kit (another room, not our cell) clipped-per-near-white pixels are 0.41-0.67 in the top
view against 0.04 on level 7 and 0.68 on level 8 (`lineages/lineage-10/render.md`). Select with
`python3 -m tasks.kit.realism.level8 <TID> --select` after level 7; `--check` proves the composed stage is level 7's
but that line. P4a stages take the same setting from the lab server (`LAB_RENDER_LOOK=sensor-linear-v1`,
physical-ai-lab a74bcfb+). It costs nothing to render (the post pass runs one operator or the other).

### What makes a kit-built object look made (for authors)

- One flat colour per part, the same on every face and every copy: real parts have a material, texture and wear.
- Machine-sharp box edges: no real edge is sharp; a 0.5-2 mm radius catches a highlight.
- Nothing printed: real fixtures, housings and stock carry part labels, lot stickers, stamps and asset tags.
- No dirt at edges, corners and seams, no handling marks where hands and parts touch.
- A bare, tidy bench: real benches carry the paper and tape of the work, and the leftovers of it.
- Dim light hides all of this; normal and bright light show it. Do not use light to hide it (D99 note 9).
