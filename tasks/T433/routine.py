"""T433 pricing station: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:stacked) is the kit's
unstack branch (routine_cfg unstack): a carton of label rolls sits on the printer; the teacher sets it aside on the table before
the normal pick (withheld in the mainline: the robot stops at the covered printer)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
