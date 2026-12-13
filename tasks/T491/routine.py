"""T491 kitting table: the kit's pick-and-place routine (tasks/kit/routine.py): the relay box is picked from the parts bin
and set down in the tray's rectangular cutout (a step taken from a held-out task). The challenge (v:stacked) is the kit's unstack branch
(withheld in the mainline): a fan box sits on the relay box; the teacher sets it down on the table first."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
