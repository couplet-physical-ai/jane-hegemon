"""T460 returns shelf: the kit's slide routine (tasks/kit/routine.py, routine_cfg slide: the carton is pushed along the
shelf into its bay, never grasped; the back stop holds it). The challenge (v:snag) is the kit's reslide branch: the
carton sits turned past the tolerance; the teacher pushes its near corner to square it, then slides it on (withheld in
the mainline: the robot stops at the turned carton)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
