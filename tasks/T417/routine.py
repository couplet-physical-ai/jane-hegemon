"""T417 cell test bench: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:finished) is the kit's
place check with `clear`: the finished carrier left in the bay goes to the done tote first (withheld in the mainline: the
robot stops at the occupied bay)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
