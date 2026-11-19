"""T442 service table: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:stacked) is the kit's
unstack branch (routine_cfg unstack): a carton of connectors sits on the meter; the teacher sets it aside on the table
before the normal pick (withheld in the mainline: the robot stops at the covered meter)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
