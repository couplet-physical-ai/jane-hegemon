"""T434 culture bench: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:tipped) is the kit's
re-orient branch (routine_cfg reorient): the container lies on its side; the teacher tips it up on its bottom edge before
the normal pick (withheld in the mainline: the robot stops at the lying container)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
