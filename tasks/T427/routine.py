"""T427 returns shelf: the kit's slide routine (tasks/kit/routine.py, routine_cfg slide: the tote is pushed along the
liner, never grasped). The challenge (v:snag) is the kit's reslide branch: the tote sits turned past the tolerance; the
teacher pushes its back corner to square it, then slides it in (withheld in the mainline: the robot stops at the turned tote)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
