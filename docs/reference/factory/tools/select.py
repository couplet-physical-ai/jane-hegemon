#!/usr/bin/env python3
"""Superseded by nets/select.py (FACTORY v1). Kept as a shim so the old command still works:

  python3 docs/reference/factory/tools/select.py --skill r1-arm-stop --engine physx-960
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != os.path.dirname(os.path.abspath(__file__))]
sys.path.insert(0, ROOT)
from nets.select import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
