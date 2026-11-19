"""T439 treatment room side table: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:stacked) is the
kit's unstack branch (routine_cfg unstack): a box of cuff covers sits on the monitor; the teacher sets it aside on the
table before the normal pick (withheld in the mainline: the robot stops at the covered monitor)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
