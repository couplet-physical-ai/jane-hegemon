"""T1302 reheat batch (L13 chain 2, lot L2): the kit's chain of existing family teachers (pick and place, the dock seat,
the hinged door, the bolt) plus matlab_gauge's wait stage for the program; lot L0's chainjudge chain (stage starts) when it
is merged, else family 9's chain."""
try:
    from tasks.kit.chainjudge import make_chain
except ImportError:   # lot L0 not merged yet
    from tasks.kit.multistep import make_chain

Routine = make_chain()
