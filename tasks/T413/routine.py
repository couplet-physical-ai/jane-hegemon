"""T413 shipping counter: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:occupied) is the kit's
place check with `clear`: the last customer's parcel left on the scale goes to the outgoing tote first (withheld in the
mainline: the robot stops at the occupied scale)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
