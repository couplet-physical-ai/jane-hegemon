"""T444 terrace bar: the kit's slide routine (tasks/kit/routine.py, routine_cfg slide: the case is pushed along the bar,
never grasped; the routine aims 8 mm past the flush position, the ledge stops it). The challenge (v:snag) is the kit's
reslide branch: the case sits turned past the tolerance; the teacher pushes its near corner to square it, then slides it
on (withheld in the mainline: the robot stops at the turned case)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
