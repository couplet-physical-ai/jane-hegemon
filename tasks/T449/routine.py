"""T449 courtyard service table: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:stacked) is the
kit's unstack branch (routine_cfg unstack): a box of receipt rolls sits on the reader; the teacher sets it aside on the
table before the normal pick (withheld in the mainline: the robot stops at the covered reader)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
