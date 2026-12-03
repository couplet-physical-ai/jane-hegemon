# Lab-Arm HD Video Plates Manifest (`lab_arm_factory`)

Clean, text-free **1920x1080, 60 fps, H.264 (`yuv420p`, `+faststart`)** Isaac Sim RTX video plates
rendered from exact audited **lab-l13 PhysX 960 Hz** (`lab-l13` commit `9ddb6bf`, T1350 rolling-ball stop)
trajectories on Tokyo `actuator-1` (L40S GPU). Zero re-simulation drift: every frame replays the exact saved
`q_deg` joint angles and `ball_p` ball states from the audited `att*.json.gz` trajectories on `stage.usda`.

**Mandatory caption rules (Felipe ruling, 04:45Z Dec 3):**
- Label every plate here **"lab arm, PhysX 960 Hz"** (real 6-joint lab arm in PhysX, `lab-l13` `9ddb6bf`).
- Never label these as learned neural nets: these plates show the audited compiled Rust controllers on the lab arm (`rust:oracle@1` privileged reference, `rust:trap@0.4` tracker-only compiled reflex, and `FR-dyn/R1` frozen classical baseline). Do not present `rust:oracle@1` as Jane's learned result.
- Paired comparison plates (`pair_s980000_k3_*`) share the exact same episode seed (`s980000`, attempt `k3`, seed `7840003`) and identical camera pose (`eye`, `tgt`, `focal`) for clean side-by-side splits.
- Zero arm-table strikes, zero self-contact failures, zero joint-range violations, zero fingertip/sustained force violations across all source episodes.

## Plate Inventory (18 plates)

| filename | controller | framing / speed | duration | size | source episode / attempt | outcome | traj_sha | audit card |
|---|---|---|---|---:|---|---|---|---|
| `trap04_s980000_k0_left_stop_wide_rt.mp4` | rust:trap@0.4 (compiled reflex) | wide 3/4 bench, 1.0x real time | 4.30s | 1.94 MB | `trap0/s980000/att0` | STOP (ok=true, held 1.83s) | `f0556f155393` | `box/trap04_24.postfix.json` + `box/audit_trap04.json` |
| `trap04_s980000_k0_left_stop_close_slow025.mp4` | rust:trap@0.4 (compiled reflex) | close-up contact, 0.25x slow-mo | 17.20s | 8.38 MB | `trap0/s980000/att0` | STOP (ok=true, held 1.83s) | `f0556f155393` | `box/trap04_24.postfix.json` + `box/audit_trap04.json` |
| `oracle_c1_s980000_k2_front_stop_wide_rt.mp4` | rust:oracle@1 (reference) | wide 3/4 bench, 1.0x real time | 4.23s | 1.90 MB | `oracle_c1_0/s980000/att2` | STOP (ok=true, held 2.27s) | `e69ddfb97f28` | `box/oracle_c1_24.json` + `box/audit_oracle_c1.json` |
| `oracle_c1_s980000_k2_front_stop_close_slow025.mp4` | rust:oracle@1 (reference) | close-up contact, 0.25x slow-mo | 16.93s | 8.20 MB | `oracle_c1_0/s980000/att2` | STOP (ok=true, held 2.27s) | `e69ddfb97f28` | `box/oracle_c1_24.json` + `box/audit_oracle_c1.json` |
| `oracle_c1_s980002_k3_left_stop_wide_rt.mp4` | rust:oracle@1 (reference) | wide 3/4 bench, 1.0x real time | 4.30s | 1.91 MB | `oracle_c1_0/s980002/att3` | STOP (ok=true, held 1.91s) | `7b2a613e54c8` | `box/oracle_c1_24.json` + `box/audit_oracle_c1.json` |
| `oracle_c1_s980002_k3_left_stop_close_slow025.mp4` | rust:oracle@1 (reference) | close-up contact, 0.25x slow-mo | 17.15s | 8.99 MB | `oracle_c1_0/s980002/att3` | STOP (ok=true, held 1.91s) | `7b2a613e54c8` | `box/oracle_c1_24.json` + `box/audit_oracle_c1.json` |
| `oracle_c1_s980086_k0_right_stop_wide_rt.mp4` | rust:oracle@1 (reference) | wide 3/4 bench, 1.0x real time | 4.15s | 1.83 MB | `oracle_c1_0/s980086/att0` | STOP (ok=true, held 1.96s) | `3f1142f6e245` | `box/oracle_c1_24.json` + `box/audit_oracle_c1.json` |
| `oracle_c1_s980086_k0_right_stop_close_slow025.mp4` | rust:oracle@1 (reference) | close-up contact, 0.25x slow-mo | 16.57s | 8.10 MB | `oracle_c1_0/s980086/att0` | STOP (ok=true, held 1.96s) | `3f1142f6e245` | `box/oracle_c1_24.json` + `box/audit_oracle_c1.json` |
| `oracle_gen_s982002_k0_right_stop_wide_rt.mp4` | rust:oracle@1 (reference) | wide 3/4 bench, 1.0x real time | 4.23s | 1.85 MB | `oracle_gen_0/s982002/att0` | STOP (ok=true, held 2.48s) | `46c5f9415597` | `box/oracle_gen_24.json` + `box/audit_oracle_gen.json` |
| `oracle_gen_s982002_k0_right_stop_close_slow025.mp4` | rust:oracle@1 (reference) | close-up contact, 0.25x slow-mo | 16.90s | 8.47 MB | `oracle_gen_0/s982002/att0` | STOP (ok=true, held 2.48s) | `46c5f9415597` | `box/oracle_gen_24.json` + `box/audit_oracle_gen.json` |
| `oracle_c1_s980080_k4_right_miss_wide_rt.mp4` | rust:oracle@1 (reference) | wide 3/4 bench, 1.0x real time | 4.27s | 1.76 MB | `oracle_c1_0/s980080/att4` | MISS/FAIL (held 0.00s) | `b86743f5adf0` | `box/oracle_c1_24.json` + `box/audit_oracle_c1.json` |
| `oracle_c1_s980080_k4_right_miss_close_slow025.mp4` | rust:oracle@1 (reference) | close-up contact, 0.25x slow-mo | 17.02s | 7.82 MB | `oracle_c1_0/s980080/att4` | MISS/FAIL (held 0.00s) | `b86743f5adf0` | `box/oracle_c1_24.json` + `box/audit_oracle_c1.json` |
| `pair_s980000_k3_front_oracle_c1_stop_wide_rt.mp4` | rust:oracle@1 (reference) | wide 3/4 bench, 1.0x real time | 4.07s | 1.86 MB | `oracle_c1_0/s980000/att3` | STOP (ok=true, held 1.18s) | `6205014202e7` | `box/oracle_c1_24.json` + `box/audit_oracle_c1.json` |
| `pair_s980000_k3_front_frdyn_miss_wide_rt.mp4` | FR-dyn/R1 (frozen baseline) | wide 3/4 bench, 1.0x real time | 4.07s | 1.94 MB | `frdyn0/s980000/att3` | MISS/FAIL (held 0.00s, no contact) | `c79eeb6a228a` | `box/frdyn_24.postfix.json` + `box/audit_frdyn.json` |
| `pair_s980000_k3_front_trap04_short_hold_wide_rt.mp4` | rust:trap@0.4 (compiled reflex) | wide 3/4 bench, 1.0x real time | 4.07s | 1.89 MB | `trap0/s980000/att3` | FAIL (short hold 0.68s < 1.0s) | `4f2d37987b86` | `box/trap04_24.postfix.json` + `box/audit_trap04.json` |
| `pair_s980000_k3_front_oracle_c1_stop_close_slow025.mp4` | rust:oracle@1 (reference) | close-up contact, 0.25x slow-mo | 16.25s | 8.01 MB | `oracle_c1_0/s980000/att3` | STOP (ok=true, held 1.18s) | `6205014202e7` | `box/oracle_c1_24.json` + `box/audit_oracle_c1.json` |
| `pair_s980000_k3_front_frdyn_miss_close_slow025.mp4` | FR-dyn/R1 (frozen baseline) | close-up contact, 0.25x slow-mo | 16.25s | 8.29 MB | `frdyn0/s980000/att3` | MISS/FAIL (held 0.00s, no contact) | `c79eeb6a228a` | `box/frdyn_24.postfix.json` + `box/audit_frdyn.json` |
| `oracle_c1_continuous_wide_rt.mp4` | rust:oracle@1 (reference) | wide 3/4 bench, 1.0x real time (5 consecutive hard-cut attempts) | 20.88s | 9.27 MB | `oracle_c1_0/s980000/att0..4` | 5/5 STOP (ok=true, held 1.18-2.28s) | `a3c78497/11441bca/e69ddfb9/62050142/dc717b16` | `box/oracle_c1_24.json` + `box/audit_oracle_c1.json` |

## Verification & Visual QA

- **Resolution / Codec:** All 18 plates verified via `ffprobe`: `1920x1080`, `60/1` fps, `h264`, `yuv420p`, `+faststart`, stripped metadata, zero text overlays.
- **Trajectory provenance:** Every plate's `traj_sha` was matched directly against the audited `att*.json.gz` files on devbox under `/data/jane-hegemon/scratch/jh-l13-dynexam/box/13.231.232.221/`.
- **Visual QA contact sheets:** 5-frame keyframe contact sheets for all 18 plates live at `/data/jane-hegemon/scratch/jh-l13-factory/qa/*_sheet.png` and were inspected visually by Hegemon: crisp lighting, full 6-joint dual-arm bench + table + rolling ball framing, clean contact shadows, zero arm-table collisions or mesh glitches, paired camera poses verified identical between `oracle_c1` and `frdyn`.
- **Source renderer:** `/data/jane-hegemon/scratch/jh-l13-factory/src/render_lab.py` (Isaac Sim RTX replay on `lab-l13` `9ddb6bf` `stage.usda`).
