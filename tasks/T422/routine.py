"""T422 conveyor end: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:stacked) is the kit's unstack
branch (routine_cfg unstack): the junction box lies on the parts box; the teacher lifts it off onto the side shelf (move_aside
into `aside`) before seating the box (withheld in the mainline: the robot stops at the stack)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
