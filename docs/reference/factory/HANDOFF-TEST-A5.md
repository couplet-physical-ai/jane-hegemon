# HANDOFF TEST: learned MLP <-> rust:trap@0.4, mid-attempt, PhysX 960 Hz

Lab arm, PhysX 960 Hz (`lab-l13` `9ddb6bf`, T1350), clean 6-lane run on set-1 (`px/hand/t2m`, `px/hand/m2t`, finished
before 14:47:59Z). Judged with `gates judge` (`box/px/hand_judge.json`, 0 mismatches), cards `box/px/hand_t2m_card.txt`
and `box/px/hand_m2t_card.txt`, contact audit `box/px/audit_hand.json`. The handoff episodes were not part of the
void16 launch's results (it never got to them), so there is a single run and no worse-of-two question here.

## Set-up (controls layer only, D103: nothing limited, clamped or bounded)
- **One ABI v1 object per direction:** `pkg_bcA_s0/hand_t2m.py` (trap@0.4 first, then the MLP) and `hand_m2t.py`
  (MLP first, then trap@0.4). Both are copies of `src/hand_reflex.py`, sha256
  `ae8ed6a27039a27054f3bece4dde706da27a463289840617d5e210527ca03ce3`; the direction comes from the file name.
- **Both controllers run every tick on the same obs,** so they share one tracker sample stream (the public nominal
  tracker); each keeps its own history. rust:trap@0.4 is the package's `ref/jldyn_rs.abi3.so` (`852455026b...`) with
  its own config (interface + `trap04_knobs.json` + the cell latency), as in its card. The MLP is the frozen
  `mlp-bcA@a5` (weights `e1f209e5...`).
- **Switch:** at the MLP front end's motion onset + 0.20 s, a 40 ms cosine cross-fade on the whole command (q, dq,
  tau_ff, gripper): w = ½ - ½ cos(π (t - t_sw) / 0.04).
- **Episodes:** gate episodes 980000 and 980001, nominal (10 ms), 5 attempts each: 10 attempts per direction, 20 in
  total, the same launcher draws as both controllers' gate cards.

## Results (credit = ball stopped AND no rule fired; joint range is a strict fail rule)
| direction | credited stops | run score (980000 / 980001 -> mean) | strike / self / range / tipF / ballF / missed / overrun fails | hook p50 / p99 (medians) / worst p99 / max us | overruns / ticks |
|---|---|---|---|---|---|
| trap@0.4 -> MLP (`t2m`) | **4 / 10** | 0.30 / 0.10 -> **0.200** | 0 / 0 / 0 / 0 / 0 / 0 / 0 | 375.8 / 804.5 / 851.6 / 1,184.3 | 0 / 9,982 |
| MLP -> trap@0.4 (`m2t`) | **7 / 10** | 0.65 / 0.30 -> **0.475** | 0 / 0 / 0 / 0 / 0 / 0 / 0 | 369.6 / 780.1 / 800.4 / 1,002.5 | 0 / 9,982 |
| reference: MLP alone, same 10 attempts (gate card) | 6 / 10 | 0.65 / 0.20 -> 0.425 | 0 / 0 / 0 / 0 / 0 / 0 / 0 | 334.1 / 454.4 (gate medians) | 0 |
| reference: trap@0.4 alone, same 10 attempts (`trap0.judge.json`, trap1 `result.json`) | 7 / 10 | 0.65 / 0.30 -> 0.475 | all 0 | | |

- The same 10 attempts under the worse-of-two headline of the MLP card: MLP alone 5 / 10 (980000 k1 counted as an
  overrun fail from the void16 launch), 0.30 / 0.20 -> 0.250.
- Raw ball stops equal the credited stops in both directions (no rule fired on any handoff attempt). Max joint excess
  0.0 deg; fingertip-table peak 0.0 N; ball sustained max 4.6 N (`t2m`) and 1.9 N (`m2t`); ball peak 12.5 N and 4.8 N.

## Reading
- **MLP -> trap@0.4 works.** Handing over 0.20 s after onset gives trap@0.4's own score on these attempts (7 / 10,
  0.475), above the MLP alone (6 / 10). The cross-fade added no rule fail and no overrun.
- **trap@0.4 -> MLP loses stops.** 4 / 10 is below either controller alone (6 / 10 and 7 / 10). The MLP was trained
  only on states the teacher produced from onset; taking over a trajectory that trap@0.4 started puts it on states it
  never saw.
- **Tick cost.** The hook times both controllers plus the blend in one call: p99 about 780-805 us, max 1,184 us, still
  inside the 2,083 us budget with 0 overruns.

## Contact audit (MuJoCo replay, `box/px/audit_hand.json`): pass
34 body pairs, 20 attempts: every arm, hand or finger pair against the table, floor or the arm itself 0.0 mm;
ball-fingers up to 1.76 mm (the intended contact); the finger-finger hull pair (6.12 mm by design) is excluded by
ruling, as on every card.

## Scope
Two episodes per direction is a functional check of the handoff, not a statistical card. It is T-H3 (functional chain)
only; T-H1 / T-H2 / T-H4 were not run.
