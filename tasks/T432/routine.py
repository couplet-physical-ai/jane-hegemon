"""T432 saw station: the kit's slide routine (tasks/kit/routine.py, routine_cfg slide: the offcut is pushed along the
table, never grasped). The challenge (v:snag) is the kit's reslide branch: the offcut sits turned past the tolerance;
the teacher pushes its back corner to square it, then slides it on (withheld in the mainline: the robot stops at the turned offcut)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
