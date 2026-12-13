"""T447 processing table: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:stacked) is the kit's
unstack branch (routine_cfg unstack): a box of spine labels sits on the dispenser; the teacher sets it aside on the
table before the normal pick (withheld in the mainline: the robot stops at the covered dispenser)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
