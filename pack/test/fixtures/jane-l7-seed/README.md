# Fixture: Jane's harness as lineage 7's seed (jane/ at 709f3ab^)

The D92 carry and merge tests (carry.test.ts, merge.test.ts) build their candidates by editing exact lines of this
harness (the "No committing or pushing" rule, `"full_set_frac": 1.0`). They read this frozen copy, not jane/, so a
lineage adoption that rewrites jane/ (709f3ab: lineage 7's Rust crystallizer skill) cannot break them.
