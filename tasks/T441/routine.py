"""T441 farm stand table: the kit's slide routine (tasks/kit/routine.py, routine_cfg slide: the box is pushed along the
table, never grasped; the routine aims 8 mm past the flush position, the board stops it). The challenge (v:snag) is the
kit's reslide branch: the box sits turned past the tolerance; the teacher pushes its near corner to square it, then slides
it on (withheld in the mainline: the robot stops at the turned box)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
