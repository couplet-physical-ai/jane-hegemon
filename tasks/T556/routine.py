"""T556 coffee roaster's green-bean store at night: the kit's pick-and-place routine (tasks/kit/routine.py, routine_cfg steps): the valve box
flat into the packing tray, then the label box on top of it (place on_item): a two-high stack (semantics adapted from Isaac Lab's task definitions (BSD-3-Clause, no code copied)).
The challenge (v:stacked) is the kit's unstack branch (withheld in the mainline): the label box already sits on the
valve box; the teacher takes it off first (semantics adapted from RLBench's task idea (ideas only, no code copied): take off, then place)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
