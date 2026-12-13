Fixtures of scripts/tests/test_libscan_line.py (jh-scan-line, Nov 26 2026): byte copies of `library/test_library.py`

- `seed_test_library.py.txt`: lineage 11's seed library (sha256 72dc1240..., the file the allow-list entry
  `own-test-import` was reviewed in);
- `n3_test_library.py.txt`, `n6_test_library.py.txt`: the same file as Jane left it in lineage 11 generation 1,
  candidate g1-189d7ae3b18e99b4, nights 3 and 6 (night/workspace/lib/library/), the drafts the draft scan refused.

Checked before copying: no task id, seed or token, and clean under the Veil lint (veil.core.lint and
scripts/veil-lint.sh). Kept as .txt so no test runner collects them.
