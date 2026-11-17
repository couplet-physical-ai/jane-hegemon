# Console

**Ansible** is the realtime console for Hegemon teaching Jane: lineages and generations, Jane's
day shifts and night dreaming, the paired gate, the sealed exam, the GPU fleet and the spend.
Jane lives in the ansible; this is where you watch her learn.

| | |
|---|---|
| Web | **<https://ansible.apps.exowatt.com>** (Exowatt SSO) |
| macOS | `brew tap couplet-physical-ai/tap && brew trust couplet-physical-ai/tap && brew install --cask ansible-console` (Apple silicon, macOS 14+; the app updates itself). Current release 0.1.2. |
| Source | `Exowatt-Labs/ansible` (private): server, publisher, client, release scripts |
| Binaries | `couplet-physical-ai/ansible-console` (public, release builds only) |
| Wire contract | `contract/CONTRACT.md` in the source repo; events: [Observability](../concepts/observability.md) |
| Feads | `robot-wlj` |

## What it shows

- **Board**: the current generation as a berth board. Rows are the champion's arm and each candidate;
  columns are SCREEN · DAY · NIGHT · DEV L2 ON · DEV L2 OFF · GUARD · GATE. A square in a berth is a
  shift running now. Press a candidate for **Jane inside it**: L1 handled share, LLM calls per shift,
  L1 p95 against the 50 ms bar, rehearsal wins and losses, library and sha, the paired matrices
  against the champion, the gate's CI bar.
- **Lineage** (pick any lineage; the running one first): score curves per exam epoch (never across a
  digest change) that start at g0 with the seed's own score as soon as the core has it, every
  gated candidate a dot; the teacher and student lanes on one generation axis (candidates by the
  drafter's label); the generations table with each generation's objective and guard; and how a
  lineage ended (its final, or not adopted without one, the held-out sealed). Every score is the
  core's per-cell score (a cell = the mean over its nights, D27).
- **Exam**: split sizes, the held-out seal, epochs, diagnostics, proposals → applied changes → reverts,
  Veil violations.
- **Fleet**: our boxes with their lanes, GPU utilisation, deadlines and $/h; the rest of the account's
  GPU boxes; quota headroom; spend.
- **Feed**: every event, newest first, with links.

**Live** shows only real events (the first real run, `smoke-real-1`, started Nov 16 23:41 UTC). **Replay** plays recorded real runs (Jane E1 r0 → r1, Hegemon dodo
rounds 1 and 2) through the same reducer, at 1×, 60× or 600×, labelled `REPLAY` on every screen.

Rules it keeps: motion is data (only a running shift, a dream, a booting box or a change moves
anything; idle is still), state is a glyph and the colour of its word (no coloured borders), dark
always, links built from server data.

## How data gets there

`ansible-publisher` (systemd user unit on devbox-farce) tails `/data/jane-hegemon/runs/*` and
`/data/jane-hegemon/fleet/status.json`, runs a read-only AWS inventory, and posts events to
`/api/v1/ingest` with an ingest token. Details: [Observability](../concepts/observability.md#how-events-reach-the-console).

```bash
systemctl --user status ansible-publisher      # on devbox-farce
journalctl --user -u ansible-publisher -n 50
```

The pack and harness write per-shift and per-dream events to `<run>/events.jsonl`, one JSON object per
line with `ts` and `event`.

## macOS app

Connect: open <https://ansible.apps.exowatt.com/connect>, press **Open in Ansible** (it hands the app a
device token through an `ansible://connect` link; the token is kept in
`~/Library/Application Support/com.exowatt.ansible/token`, mode 0600, never in the Keychain). Revoke
tokens on the same page.

Updates: the app checks the public binaries repo's `latest.json`, and **Relaunch to update** swaps the
bundle in place (two renames). `brew upgrade --cask --greedy ansible-console` also works.

Release gates (on the Mac mini, before a release becomes Latest): a fresh `brew` install that
connects with a token file, an in-app update from the previous release (0.1.0 → 0.1.1 and 0.1.1 → 0.1.2 proven
Nov 17), and a live soak that cycles Board, Feed, Lineage and Fleet and revisits Board and Feed
with flat memory (the gate is written down in the ansible repo's `docs/RELEASING.md`).

## Runbook

| symptom | look at |
|---|---|
| web shows `stale` for a source | `journalctl --user -u ansible-publisher` on devbox-farce; AWS SSO expiry shows as a `fleet inventory: AWS session expired` note |
| app says Unauthorized | mint a new token on `/connect` |
| deploy | `gh rr status -R Exowatt-Labs/ansible` (Roadrunner) |

## Checks before every web deploy

`scripts/web-build.sh` builds the client and runs the **visual gate** before it writes `web/`: the new
build served against the LIVE data through a read-only mirror (`scripts/live-proxy.ts`, a read-only
service token), on Chromium and WebKit at 1280×800, 1440×900 and 1920×1080, on every view. It fails
on a document that scrolls, a light `html`/`body` background or a light band revealed by
over-scrolling, text past the window edge or clipped or overlapping, and a scroll container whose
last row is cut off. Shots land in `/data/ansible/tmp/visual-gate/<time>/` on devbox-farce.
