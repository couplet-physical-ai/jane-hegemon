#!/usr/bin/env python3
"""A fake `journalctl --user` for scripts/tests/test_archive_health.py (JH_JOURNALCTL): prints $FAKE_JOURNAL (the lines a
`--grep` would match). Never on a real PATH."""
import os
import sys

p = os.environ.get("FAKE_JOURNAL", "")
if p and os.path.exists(p):
    sys.stdout.write(open(p).read())
    sys.exit(0)
sys.exit(1)   # journalctl --grep: no match
