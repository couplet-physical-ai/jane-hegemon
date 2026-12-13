"""T431 tool cart: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:stacked) is the kit's
unstack branch (routine_cfg unstack): a folded shop towel lies on the battery; the teacher sets it aside on the cart
before the normal pick (withheld in the mainline: the robot stops at the covered battery)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
