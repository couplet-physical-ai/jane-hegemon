"""T494 fabrication shop parts cart: the kit's pick-and-place routine (tasks/kit/routine.py): the paint carton is picked from
the cart's top tray and set down standing in the near shelf bin. The challenge (v:tipped) is the kit's reorient branch
(withheld in the mainline): the carton lies on its side; the teacher stands it up, red end flap up, first."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
