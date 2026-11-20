"""T467 cold room shelf: the kit's pick-and-place routine (tasks/kit/routine.py) with the reorient branch: the tip
box is picked from the shelf and set down standing in the in-test tray. The challenge (v:tipped) is the kit's reorient
branch (withheld in the mainline): the box lies on its side; the teacher stands it up (green lid end = top)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
