"""T464 stores rack: the kit's pick-and-place routine (tasks/kit/routine.py) with the reorient branch: the gland box
is picked from the deck and set down standing in the kit tray. The challenge (v:tipped) is the kit's reorient branch
(withheld in the mainline): the box lies on its side; the teacher stands it up (orange lid end = top)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
