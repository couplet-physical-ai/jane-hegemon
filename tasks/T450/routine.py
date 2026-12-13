"""T450 tool cart: the kit's insert routine (tasks/kit/routine.py, routine_cfg insert): the meter is picked from the mat
and seated in its fitted dock, squared to it, then checked within the seat tolerance. The challenge (v:jam) is the kit's
reseat branch: the meter hangs tilted on the dock's lip; the teacher lifts it off, squares it and seats it again
(withheld in the mainline: the robot stops at the unseated meter)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
