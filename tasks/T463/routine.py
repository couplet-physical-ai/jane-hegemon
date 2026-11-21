"""T463 stores rack: the kit's pick-and-place routine (tasks/kit/routine.py) with the reorient branch (routine_cfg
reorient): the bottle is picked from the deck and set down standing in the kitting tote. The challenge (v:tipped) is the
kit's reorient branch: the bottle lies on its side; the teacher stands it up on its bottom edge (red cap = top end), then
does the normal pick (withheld in the mainline: the robot stops at the lying bottle)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
