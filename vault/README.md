# vault/: the sealed held-out

Design: [docs/concepts/splits-vault.md](../docs/concepts/splits-vault.md). Interface:
[pack/CONTRACT.md](../pack/CONTRACT.md) ("Vault API"). Python stdlib + the `aws` and `openssl` CLIs.

The Vault draws a lineage's held-out cells, seals them away from this machine, writes only a digest into
the repo, and hands the seeds to `final` exactly once, under the pre-registered `ADOPTION-RULE.md`.

## Usage

```bash
# 1. Draw + seal (Hegemon, before generation 0). FILE: one P4a/<cond>/<profile> per line (# comments ok) or a JSON array.
python -m vault draw --lineage 1 --scenarios FILE --reps 3
#    -> vault/digests/lineage-1.json         digest (commit it)
#    -> vault/digests/lineage-1.tokens.json  {lineage, reps, tokens: ["H1-<sha8>", ...]}  -> pack exam.heldout
# 2. Register the filled rule (before final starts; refused once state.json has finalStarted or final.json exists)
python -m vault register-rule --lineage 1 --rule RUN/ADOPTION-RULE.md
# 3. The one held-out touch, inside final (after finalStarted, before final.json)
python -m vault release --lineage 1 --run RUN        # -> RUN/heldout/cells.json {token: {scenario, seeds}}
# Any time: the sealed blob exists, is SSE-KMS and matches the digest (no decryption)
python -m vault verify --lineage 1
# Seed overlap (D40; scripts/freeze.sh, lineage 3+ with exam seed_check): compared inside the Vault, counts only.
#   --scope lineage (default): this lineage's drawn held-out seeds vs FILE; --scope ledger: every seed ever drawn vs FILE
python -m vault check-overlap --lineage 3 --against FILE [--scope ledger]     # exit 0 PASS, 2 overlap (FAIL)
#   draw --avoid FILE: seeds used outside the Vault (stage/seedcheck.py) are never drawn
python -m vault draw --lineage 3 --scenarios FILE --reps 4 --avoid FILE
```

FILE is a JSON list of seeds or `stage/seedcheck.py`'s `used.json` (its `union`).

`--digests DIR` (before the subcommand) points at another digest dir (smoke tests). Exit codes: 0 ok,
2 refused, 3 AWS error (3 + "SSO" = the `exowatt-sso` session expired: a human logs in, the Vault never
starts a device login), 4 integrity failure. Every call, ok or refused, appends one line to
`vault/digests/lineage-N.log.jsonl` (no secrets).

## What lives where

| what | where | in clear? |
|---|---|---|
| mapping `token -> {scenario, seeds[]}` + salt + reps | `s3://exowatt-ml-models-340752802981/jane-hegemon/vault/lineage-N/heldout.enc` (SSE-KMS; `openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -md sha256`) | no |
| its key (random 32 bytes, hex) | Secrets Manager `jane-hegemon/vault/lineage-N` (us-east-1) | no |
| every seed ever drawn, by lineage (the used-seed ledger) | `s3://…/jane-hegemon/vault/ledger/used-seeds.enc`, key in `jane-hegemon/vault/ledger`; conditional writes (`--if-match` ETag) | no |
| digest: tokens, reps, counts, `plaintext_sha256` (of the salted canonical JSON), `ciphertext_sha256`, `s3_uri`, `secret_id`, `drawn_at`, `rule_registrations[]`, `releases[]` | `vault/digests/lineage-N.json` (committed) | no seeds, no conditions per token |
| released cells | `RUN/heldout/cells.json` (dir 700, file 600) + `RUN/vault-release.json` marker | yes, after `release` only |

## Safety properties

- **Seeds:** `os.urandom`, rejection-sampled (no modulo bias) inside 970000-979999; distinct within a
  lineage and, through the sealed ledger, never reused across lineages (the ledger is burned before
  the lineage blob is written, so a crash never frees a seed). Every seed is re-checked against the
  block and the forbidden ranges (bake-off, Jane validation, proof, our train/dev/guard).
- **Tokens:** `H<lineage>-<sha8>`, sha256 of `salt|scenario` with a secret 16-byte salt sealed in the
  blob. Sorted in the digest; they reveal neither the scenario nor a seed. The plaintext hash is of
  the salted JSON, so it can't confirm a guessed seed set.
- **Keys:** never on a command line, in a file, a log or a commit. openssl reads the key from an
  inherited pipe (`-pass fd:N`); Secrets Manager reads it from another (`--secret-string
  file:///dev/fd/N`). Plaintext passes openssl on stdin/stdout only. The only temp files are
  ciphertext bodies for `s3api put/get-object`, mode 600 in `/dev/shm`, deleted at once.
- **Every command is bounded:** `timeout 60 aws … --no-cli-pager --region us-east-1 --profile
  exowatt-sso` and `timeout 60 openssl …`; the runner refuses anything else.
- **Drawn once:** `draw` refuses if the digest, the lineage secret, the S3 blob or a ledger entry for
  the lineage already exists; the blob is written `--if-none-match '*'`.
- **Released once, only inside final:** `release` refuses unless `RUN/state.json` has `finalStarted`,
  `RUN/final.json` does not exist, the last registered rule belongs to this run dir, `RUN/ADOPTION-RULE.md`
  has the registered sha256 and its mtime is not after the registration time, and the rule was
  registered before `finalStarted`. A second release is refused by the run-dir marker and by the
  digest's release log. The blob is fetched, checked (ciphertext sha, decrypt, plaintext sha, tokens)
  in memory before anything is recorded; the release is recorded before `cells.json` appears, so a
  crash fails closed.
- `register-rule` refuses once final started or `final.json` exists, and refuses the unfilled template.

## Smoke result (Nov 16, 2026)

Real AWS, throwaway lineage `smoke-vault`, 2 scenarios × 1 rep, digests in a temp dir (not committed):
`draw` sealed 2 cells (blob 304 B, SSE-KMS; ledger secret + `ledger/used-seeds.enc` created), `verify`
ok, `register-rule` ok, `release` refused without `finalStarted`, refused after a `touch` of the rule,
then released 2 tokens / 2 cells (dir 700, file 600, seeds in 970000-979999), a second `release` was
refused, `verify` ok (released 1x). No seed appeared in the digest, log or marker; no `/dev/shm`
leftovers. The smoke secret was force-deleted and the smoke blob removed (bucket unversioned). The
smoke lineage's 2 seeds stay burned in the ledger, so `smoke-vault` can't be drawn again; use a new id.

## Known gaps

- If `draw` dies after burning the ledger but before the digest is written, the lineage id is spent
  (secret/blob/ledger refuse a retry); draw under a new lineage id.
- The release log in the digest is the repo copy on the machine that ran `release`; commit it.
- `cells.json` keeps seeds in clear in the run dir after release (by design: the lane runner needs
  them); keeping the crystallizer out of `RUN/heldout/` is the box's filesystem permissions' job.
