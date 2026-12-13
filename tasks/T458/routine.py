"""T458 cold room shelf: the kit's insert routine (tasks/kit/routine.py, routine_cfg insert): the sample carton is picked
from the shelf and seated in the in-test rack's fitted slot, squared to it, then checked within the seat tolerance. The
challenge (v:jam) is the kit's reseat branch: the carton hangs tilted on the slot's lip; the teacher lifts it off,
squares it and seats it again (withheld in the mainline: the robot stops at the unseated carton)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
