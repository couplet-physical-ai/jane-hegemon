"""T405 kitchen pass: the kit's pick-and-place routine (tasks/kit/routine.py), the place the first free cup ring of the
delivery tray (`spots`, `spots_any`). The challenge (v:taken) is the kit's position check: ring 1 holds another order's
drink, so the teacher uses ring 2 (withheld in the mainline: the robot stops at the taken ring). The drink is
`movable` (perceived, not in the collision map)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
