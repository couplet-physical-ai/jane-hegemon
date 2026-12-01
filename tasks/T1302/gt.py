"""T1302 referee: lot L0's chainjudge (weighted stages, the program / temperature state model, hot contact) when it
is merged, else family 9's ordered goals (the chain block is ignored there)."""
try:
    from tasks.kit.chainjudge import score  # noqa: F401
except ImportError:   # lot L0 not merged yet
    from tasks.kit.multistep import score  # noqa: F401
