# vault/: the sealed held-out

Design only; nothing is built. Design: [docs/concepts/splits-vault.md](../docs/concepts/splits-vault.md).

The Vault is a separate process with its own S3 prefix (`s3://…/jane/vault/`, SSE-KMS) and its own key.

1. It draws held-out sets from the generator and writes **only a digest** into the repo or run dir.
2. It hands seeds to the lane runner only when `final` presents the pre-registered `ADOPTION-RULE.md`
   hash.
3. Held-out runs write to a separate run dir the crystallizer cannot read (filesystem permissions on
   the box).
4. Once per lineage. Spent held-out rotates into dev; fresh sealed sets are drawn where scripted
   policies score alike.

Nothing that names a held-out seed, cell or result is ever committed here. `.gitignore` refuses
`heldout*` and `*.env` as a second line of defence.
