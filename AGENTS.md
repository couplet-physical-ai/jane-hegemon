# AGENTS.md: hard rules for jane-hegemon

Read this before you change anything here, draft a candidate, start a GPU box or run a lineage. These
rules come from `Exowatt-Labs/hegemon` `AGENTS.md`, the Teacher Covenant
(`Exowatt-EMS/site-ems-ui` `hegemon/TEACHER-COVENANT.md`), the architecture in
`docs/architecture/index.md`, and Felipe's standing rules. Where they overlap, the stricter one wins.

## Models

- **Jane** runs on Claude Opus 5.5 (`global.anthropic.claude-opus-5-5`) at effort **`high`**.
- **Hegemon, the agent in charge,** runs on Claude Fable 5.2 (`anthropic/claude-fable-5-2`) at thinking **`high`**
  (Felipe's request, Nov 23 2026, D100; before that, and again Nov 27 – Dec 1 2026 during a provider outage, Opus 5.5
  at effort `xhigh`; back on Fable since Dec 1 by Felipe's ruling, D100 addendum). It decides, orchestrates, reviews,
  and writes decisions, briefs and docs.
- **Hegemon's drafter** (the core's candidate drafter, `core/drafter.ts`) stays on Claude Opus 5.5 on Bedrock. Its
  effort is `JH_DRAFT_EFFORT`, `high` as the lineages run (`scripts/lineage.sh`).
  Known risk: `xhigh` drafts came back `content_filtered` on Bedrock in lineages 15–21. A filtered
  draft is re-sent identically; it is never "repaired blind".
- **Never draft candidates or write code with Fable.** Not for Jane, not for the drafter, not for any helper.
  `core/drafter.ts` refuses any model id matching `/fable/i`; keep it that way. The agent in charge being on Fable
  does not change this: candidates come from the Opus drafter, and code comes from Opus or Sonnet workers.

## Never

- **Never let Jane learn that it is in a simulation.** Every Jane-facing byte passes the Veil (tool
  results, images, captions, logs, file paths, timestamps, Feads tickets, error messages). Nothing
  under `jane/` may use a word from `veil/vocabulary.txt`; CI (`scripts/veil-lint.sh`) fails closed.
  A Hegemon candidate that breaks the Veil is rejected like Ender's exam-text lint. The vocabulary
  is tighten-only.
- **Never build limits into a robot, sim server, backend, shared motion code or robot model** (URDF,
  MJCF, USD, OrbLang): no joint, velocity or effort limits, clamps, workspace bounds, rate limiting
  or e-stop latches. Safety limits live only in the controls layer. Interference profiles are
  world-side perturbations, never limits.
  Recorded physical specs of the real arm (a motor's torque ceiling, its torque-speed behaviour, the
  controller's gains, the arm's give under load) are physics, not limits: they go into the model
  (D103, Felipe). Hard stops of any kind never do: no mechanical end stops, no e-stops, no trips.
- **Never touch the referee (`learning/eval/referee.py`), physics or robot models.** They are human
  owned (Felipe/Collin) and frozen into the exam digest.
- **No budget (D101):** no dollar cap applies to runs, workers or boxes, and spend is not tracked or reported. Plan
  on speed and coverage; stop idle boxes and keep every launch's time cap. Smoke tests use fake evaluators.
- **Never request an AWS quota increase.** Quota is a human decision (Felipe/Collin). The fleet packs
  lanes onto what the quota allows today.
- **Never start, stop, terminate or re-tag a box you did not launch.** The fleet controller changes the
  lifecycle only of instances tagged `exowatt:controller=jane-hegemon`, recorded in its state file and
  not on the deny-list. Everyone else's boxes (the devboxes `dodo-sim*` pool, `arch-bench*`,
  `dsv4-serve`, `nemotron-transcribe-ec2`, `athena-*`, `emu-build-box`, `ercot-analyst-*`,
  `eden-eval-*`, `exowatt-omniverse-*`, and Felipe's own `vla-*`/`superdroid-*`/`yam-*` boxes unless
  he names them) are never started, stopped, terminated or re-tagged. `docs/infra/gpu-fleet.md` has
  the list.
- **Never evict another tenant.** Don't kill, disable or log out anyone's processes, services, desktops
  or DCV sessions, on any box, ours included. Stop only our own lane processes, by recorded PID.

## GPUs are shared (decision D18, Nov 16, 2026)

Felipe: "our GPUs are shared — it's OK to share as long as we are still getting cycles in."

- **Co-tenancy is normal, not an error.** Another user's GPU process, an ssh user or a DCV desktop on a
  box doesn't fail the health gate and doesn't stop our lanes from being scheduled there.
- **Capacity, not exclusivity.** Lanes per box = what fits in free GPU memory and free vCPU right now
  (≤ 1 Isaac server per 4 free vCPU, 3–7 GB GPU each, with headroom), measured on every probe.
- **We need cycles.** When our lanes on a box run below 50 % of their expected rate for 15 min, the box
  is *starved*: move our lanes elsewhere or add capacity. The other tenant keeps the box.
- **Guest boxes.** Our lanes may run on shared boxes we don't own (the opt-in guest pool) as a
  non-mutating guest: ssh in, run our lanes under `~/jane-lanes/`, clean up only our own processes.
- **Stopping a box we own that another tenant is actively using:** don't. Stop our lanes, leave the
  box to them, and record it. It still auto-offs at its `exowatt:shutoff-at`.
- **Never let a generation, the drafter or the crystallizer see held-out.** Held-out lives in the
  Vault, is touched once per lineage by `final`, under an `ADOPTION-RULE.md` written into the run
  dir before `final` starts. `evaluate` refuses held-out outside `final`.
- **Never let dev or guard logs reach the crystallizer.** Jane dreams on the train pool only,
  enforced by filesystem permissions on the box, not just a sentence in a brief.
- **Never compare scores across exam digests, never edit an exam mid-lineage, never select an exam
  change by the score it produces.** Instrument domains are `propose`d and `apply`d between lineages.
- **Never tune interference severity on results.** Severity is set before the lineage from physics and
  lab observation.
- **Never let Hegemon write reflexes or judges.** Hegemon changes how Jane learns, not what Jane
  learned. The L1 library `rK.py` and judge models belong to Jane's crystallizer.
- **Never publish outside Exowatt.** The repo is private; the docs go only to
  `jane-hegemon.docs.exowatt.com`. No Vercel, Netlify, GitHub Pages or any other external host.
- **Never use Docker PostgreSQL** (or any containerized PostgreSQL). Native PostgreSQL only, if a
  database is ever needed.
- **Never run a command that can hang or prompt.** Every shell command gets a `timeout`; ssh uses
  `-o BatchMode=yes -o ConnectTimeout=10`; git uses `GIT_TERMINAL_PROMPT=0`; Postgres CLIs use `-w`.

## Never starve devbox-farce (HARD RULE, Felipe, Nov 16, 2026)

devbox-farce runs every agent session (Hegemon, the overseer, the console, robo-novel and others). An OOM kill or
CPU starvation there takes all of them down.

- **Bulk CPU work runs on dedicated boxes**: MuJoCo lanes, parity batches, sweeps, DR and data generation go on CPU
  spot boxes (c7i / c8g / c7a; on-demand only if spot is unavailable) launched through `python -m fleet` with the
  usual owner tags, `exowatt:shutoff-at` and idle-sweep. CPU (Standard family) quota is separate from the G/P GPU
  quotas; check it with `python -m fleet quota`. Never request a quota increase.
- **On the devbox, only tiny things**: unit tests, small parity probes, builds. Cap them at **4 cores and 8 GB in
  total** (`systemd-run --user --scope -p CPUQuota=400% -p MemoryMax=8G -- <cmd>`, or `nice -n 19` plus
  `ulimit -v`), and keep them short.
- **Check first**: before any local run, read `free -g` and the load (`nproc`, `uptime`); skip the run if available
  memory is under 16 GB or the 1-minute load is above half the cores.
- **Never** run a CPU lane pool, a parallel sweep or a heavy build on the devbox without those caps.

## The Teacher Covenant (applies in full)

1. The teacher never grades its own homework: the exam is never selected by scores.
2. The answer key is locked away: referee, ground truth, frozen suite, held-out and guardrails are
   frozen, and a cross-domain check enforces the same list a second time.
3. Grades are only compared under the same exam digest.
4. The exam is set before the course starts and verified byte-identical every generation.
5. Exam changes may make the test harder or saner, never kinder to the current student.
6. The judge only sees ground truth, never anything the student can influence.
7. The final exam is touched exactly once.
8. Everything is reversible and auditable: a revert bundle before every write, a ledger row after.
9. The student can't be quietly handed the answers: allowlists at draft time and at the write path.
10. Gate-passing changes may apply autonomously; the gates are the fairness review.
11. The teacher must look for an unfair exam and fix it (duty to look, act and track).
12. The student is on the operator's side: a candidate's claim must hold for a real lab whose events,
    evaluation boundary and scorer are undisclosed.

Quoted in full, with the Jane-specific reading of each, in `docs/concepts/exam-repair.md`.

## Always

- Ship small: commit, push to main, let CI and the docs publish run, verify. No finished work left in
  a worktree.
- Push only with `bash scripts/push.sh` from your own worktree: rebase, push guard, push, live
  fast-forward, exam digest (docs/operations/pushing.md). Never `--no-verify`, never `git reset` onto a shared ref.
- Robot evals and training go through arch-bench / the `learning.eval` referee (Collin's harness of
  record), through published CLIs only. Never edit another team's code, boxes or models from a pack.
- Record spend: every run row carries `usd`; the drafter's tokens are priced in hegemon core.
- New non-trivial logic gets a test.
- In the console: motion is data (idle is still) and no coloured borders, rails or tinted boxes.
- Simplest thing that works. Reuse before adding; delete before adding.

## CI/CD

This repo builds and publishes its docs (https://jane-hegemon.docs.exowatt.com) on **Roadrunner** (Exowatt's Woodpecker + Dagger CI, `.woodpecker/`). Check builds with `gh rr status`, `gh rr watch`, `gh rr logs`, `gh rr rerun` (install: `gh extension install Exowatt-Labs/gh-roadrunner && gh alias set rr roadrunner --clobber`) — `gh run` only sees GitHub Actions, where docs publishing is a manual emergency path only (`gh workflow run deploy-docs.yml --ref main` if the Roadrunner publish is down). Console: https://cicd.apps.exowatt.com.

CI (`.woodpecker/ci.yaml`) runs the Veil lint on every pull request and push, and a strict docs build
on pull requests that touch the docs.

## Standing duty: first-time tasks

Every lineage from lineage 3 on authors brand-new tasks that Jane is scored on cold (first-time-dev in every gate,
first-time-held-out sealed for the final); they graduate into the known set at the next boundary. Full duty:
[docs/concepts/hegemon.md, "Standing duty: first-time tasks"](docs/concepts/hegemon.md). Never leak a first-time task
into Jane's logs, library, rehearsals or the drafter's dossier.
