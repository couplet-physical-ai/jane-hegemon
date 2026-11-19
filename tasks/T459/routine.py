"""T459 cold room shelf: the kit's slide routine (tasks/kit/routine.py, routine_cfg slide: the shipper is pushed along the
shelf, never grasped; the routine aims past the flush position, the stop holds it). The challenge (v:snag) is the kit's
reslide branch: the shipper sits turned past the tolerance; the teacher pushes its near corner to square it, then slides
it on (withheld in the mainline: the robot stops at the turned shipper)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
