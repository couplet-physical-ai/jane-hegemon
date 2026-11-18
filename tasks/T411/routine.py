"""T411 returns room: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:slid) is the kit's `look
again` branch: the case is not at the front of the drop bin where the station was taught to find returns, so the teacher
looks over the whole bin (the pick region widened by wide_m) with the pole camera, then from a wrist camera (withheld in
the mainline: the robot stops, item not seen)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
