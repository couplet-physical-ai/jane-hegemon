"""T425 PPE station: the kit's pick-and-place routine (tasks/kit/routine.py), two steps sorted by lid colour (routine_cfg
colours). The challenge (v:stacked) is the kit's unstack branch (routine_cfg unstack): the blue box sits on the yellow one;
the teacher sets it on the shelf (move_aside into `aside`, inside the second step's pick region) before the first pick
(withheld in the mainline: the robot stops at the stack)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
