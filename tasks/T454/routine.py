"""T454 potting bench: the kit's insert routine (tasks/kit/routine.py, routine_cfg insert): the label tin is picked from
the bench and seated in its fitted slot in the crate, squared to it, then checked within the seat tolerance. The
challenge (v:jam) is the kit's reseat branch: the tin hangs tilted on the slot's lip; the teacher lifts it off,
squares it and seats it again (withheld in the mainline: the robot stops at the unseated tin)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
