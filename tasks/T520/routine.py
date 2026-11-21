"""T520 cold room shelf: the kit's insert routine (tasks/kit/routine.py, routine_cfg insert): the strip box is picked from the
shelf and seated in the fitted in-test slot, squared to it (semantics adapted from Isaac Lab's task definitions (BSD-3-Clause, no code copied)). The challenge (v:stacked) is the kit's
unstack branch (withheld in the mainline): a label pack sits on the box; the teacher takes it off first."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
