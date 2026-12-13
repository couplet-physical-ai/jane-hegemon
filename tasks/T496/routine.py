"""T496 network room staging rack: the kit's pick-and-place routine (tasks/kit/routine.py): the patch-cord box is picked
from the shelf and set down standing in the install tray. The challenge (v:tipped) is the kit's reorient branch (withheld
in the mainline): the box lies on its side; the teacher tips it up on its bottom edge first."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
