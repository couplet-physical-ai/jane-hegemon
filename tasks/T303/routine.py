"""T303 kitting table: the kit's pick-and-place routine (tasks/kit/routine.py) in three steps (spool, bracket, vial)
from the parts bin into the foam tray's cutouts. Each step checks its cutout first (`place_check`): another part in it
(the challenge v:taken) is moved to its own cutout before the step's part goes in (withheld in the mainline)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
