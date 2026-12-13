"""jhllm: Jane's LLM client under its short name. The code is floor/llm.py (it ships to every lane with floor/); this
module is that same module object, so `import jhllm` and `from floor import llm` share state (registered policies).

    python3 jhllm.py show | check          # = python3 -m floor.llm show | check
"""
import sys

from floor import llm as _llm

if __name__ == "__main__":
    sys.exit(_llm.main())
sys.modules[__name__] = _llm
