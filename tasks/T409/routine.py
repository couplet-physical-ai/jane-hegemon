"""T409 dispensing bench: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:stale) is the kit's
place check with `clear`: an uncollected bag left in bin 3 goes to the returns tote first (withheld in the mainline: the
robot stops at the full bin)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
