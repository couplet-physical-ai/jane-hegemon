"""T429 returns bench: the kit's slide routine (tasks/kit/routine.py, routine_cfg slide: the stack is pushed along the
bench, never grasped). The challenge (v:snag) is the kit's reslide branch: the stack sits turned past the tolerance; the
teacher pushes its back corner to square it, then slides it on (withheld in the mainline: the robot stops at the turned stack)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
