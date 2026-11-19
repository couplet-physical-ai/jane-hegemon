"""T435 service bench: the kit's slide routine (tasks/kit/routine.py, routine_cfg slide: the toolbox is pushed along the
bench, never grasped). The challenge (v:snag) is the kit's reslide branch: the toolbox sits turned past the tolerance; the
teacher pushes its near corner to square it, then slides it on (withheld in the mainline: the robot stops at the turned toolbox)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
