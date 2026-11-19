"""T421 sample prep bench: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:tipped) is the kit's
re-orient branch (routine_cfg reorient, tipped about y): the box lies on its side; the teacher stands it up before the normal
pick (withheld in the mainline: the robot stops at the lying box)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
