"""T404 rework bench: the kit's pick-and-place routine (tasks/kit/routine.py). The place is the fixture's nest (item_yaw_deg
0: the module goes in square). The challenge (v:unloaded) is the kit's place check with `clear`: a module already in the
nest is moved to the tested tote first (withheld in the mainline: the robot stops at the full nest)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
