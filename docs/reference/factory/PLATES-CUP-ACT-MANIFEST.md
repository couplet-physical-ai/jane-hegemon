# Lab-Arm Cup Catch & Neural-Net Activations Plates Manifest (`factory_cup_act`)

Clean **1920x1080, 60 fps, H.264 (`yuv420p`, `+faststart`)** Isaac Sim RTX video plates rendered on the lit
Physical AI Lab stage (`lab-l13` commit `9ddb6bf` `stage.usda`, Tokyo `actuator-1` L40S GPU) from exact recorded
trajectories of the learned lab-arm cup-catch MLP `r2a17-s0` (`137 -> 256 -> 256 -> 3`, 101,891 params,
checkpoint `/data/jane-hegemon/dyn/ckpt/actuator-1/t5/4e1a457/train/runs/r2a17-s0/policy.pt`, weights sha256
`c9f33f502f9d6820e9896903b6f7d70dbbef575bfa8bbd3cbe2e0c56e0e08a99`).

**Mandatory caption & honesty rules (Felipe / overseer ruling, Dec 3):**
- **Label every plate in this set `"lab arm model in MuJoCo"`** — NEVER `"lab arm, PhysX 960 Hz"`. Trajectories
  were recorded on the real 6-joint OpenYAM v2 lab-arm MJCF in **MuJoCo 2 kHz** (`armr2env.py`, Amendment 17
  self-collision world ON, eval seed stream `90000`, 64 attempts: 14 wins = `0.21875` mean credit) and replayed
  frame-for-frame on the Physical AI Lab Isaac Sim RTX stage (zero re-simulation drift).
- **Honest benchmark context (FACT-SHEET A6):** `r2a17-s0` scores **0.216 mean credit** vs scripted expert **0.168**
  in training `eval.json` (random latency U[0, 20] ms; fixed-latency card `0.234 / 0.227` vs `0.202 / 0.163` at
  `0 / 20 ms`), while compiled `rust:cupcatch@0.5` scores **75 / 100** on the demo cup in MuJoCo. **No PhysX 960 Hz
  cup-catch card exists.**
- **Activation shots (`factory_arm_cup_activations_*`):** secondary activation plates (primary PhysX 960 Hz
  activations on the lab arm come from A5). Every activation tile, connection weight line, and output trace is a
  **100% real recorded tensor value** (`x_norm` [137], `h1` [256], `h2` [256], `act` [3], `W0/W1/W2`) from exact
  attempt `e017`, synced frame-for-frame to the Isaac Sim RTX arm replay. Zero decorative animation; zero colored
  border UI.

## Plate Inventory (11 plates)

### A. Text-Free Learned Lab-Arm Cup Catch Plates (8 plates, `r2a17-s0`)

| filename | label / engine | framing / speed | duration | size | attempt (`seed 90000`) | outcome | contact audit |
|---|---|---|---:|---:|---|---|---|
| `factory_cup_r2a17_e008_success_wide_rt.mp4` | lab arm model in MuJoCo | wide 3/4 bench, 1.0x real time | 2.10s | 1.08 MB | `e008` | CATCH SUCCESS (credit=1) | 0 strikes, 0 self, 0 range |
| `factory_cup_r2a17_e008_success_close_slow025.mp4` | lab arm model in MuJoCo | close-up cup, 0.25x slow-mo | 6.42s | 3.61 MB | `e008` | CATCH SUCCESS (credit=1) | 0 strikes, 0 self, 0 range |
| `factory_cup_r2a17_e017_success_wide_rt.mp4` | lab arm model in MuJoCo | wide 3/4 bench, 1.0x real time | 2.65s | 1.31 MB | `e017` | CATCH SUCCESS (credit=1) | 0 strikes, 0 self, 0 range |
| `factory_cup_r2a17_e017_success_close_slow025.mp4` | lab arm model in MuJoCo | close-up cup, 0.25x slow-mo | 6.42s | 3.65 MB | `e017` | CATCH SUCCESS (credit=1) | 0 strikes, 0 self, 0 range |
| `factory_cup_r2a17_e045_success_wide_rt.mp4` | lab arm model in MuJoCo | wide 3/4 bench, 1.0x real time | 2.70s | 1.29 MB | `e045` | CATCH SUCCESS (credit=1) | 0 strikes, 0 self, 0 range |
| `factory_cup_r2a17_e045_success_close_slow025.mp4` | lab arm model in MuJoCo | close-up cup, 0.25x slow-mo | 6.42s | 3.83 MB | `e045` | CATCH SUCCESS (credit=1) | 0 strikes, 0 self, 0 range |
| `factory_cup_r2a17_e022_failure_bounceout_wide_rt.mp4` | lab arm model in MuJoCo | wide 3/4 bench, 1.0x real time | 2.83s | 1.39 MB | `e022` | HONEST FAILURE (bounce-out, credit=0) | 0 strikes, 0 self, 0 range |
| `factory_cup_r2a17_e022_failure_bounceout_close_slow025.mp4` | lab arm model in MuJoCo | close-up cup, 0.25x slow-mo | 7.22s | 4.46 MB | `e022` | HONEST FAILURE (bounce-out, credit=0) | 0 strikes, 0 self, 0 range |

### B. Real Neural-Net Activations Synced with Lab Arm (3 plates, `r2a17-s0` `e017`, secondary to A5)

| filename | label / engine | framing / speed | duration | size | attempt | content |
|---|---|---|---:|---:|---|---|
| `factory_arm_cup_activations_split_rt.mp4` | lab arm model in MuJoCo (secondary) | split-screen wide + live MLP 137->256->256->3, 1.0x real time | 2.65s | 2.91 MB | `e017` | Real per-tick forward-pass activations synced to wide arm catch |
| `factory_arm_cup_activations_catch_split_slow025.mp4` | lab arm model in MuJoCo (secondary) | split-screen close-up + live MLP 137->256->256->3, 0.25x slow-mo | 6.42s | 3.40 MB | `e017` | Real per-tick activations synced to close-up ball-in-cup catch |
| `factory_arm_cup_activations_diagram_rt.mp4` | lab arm model in MuJoCo (secondary) | standalone MLP activations diagram, 1.0x real time | 2.65s | 2.32 MB | `e017` | Clean diagram-only feed for OCL compositing |

## Verification & Visual QA

- **Resolution / Codec:** All 11 plates verified via `ffprobe`: `1920x1080`, `60/1` fps, `h264`, `yuv420p`, `+faststart`, stripped metadata.
- **Visual QA contact sheets:** 5-frame keyframe contact sheets for all 11 plates live at `/data/jane-hegemon/scratch/jh-l13-factory-cup/qa/*_sheet.png` and were visually inspected by Hegemon: crisp AA, lit Physical AI Lab stage, clean ball-in-cup alignment on all 3 successes (`e008`, `e017`, `e045`) and clear rim bounce-out on honest failure (`e022`), legible dark-studio Exowatt activation matrices with zero clipping and zero colored-border UI.
- **Source scripts & recordings:** `/data/jane-hegemon/scratch/jh-l13-factory-cup/{src,rec,render_json}/`.
