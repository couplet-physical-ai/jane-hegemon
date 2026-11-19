"""T456 stores rack: the kit's insert routine (tasks/kit/routine.py, routine_cfg insert): the contactor box is picked from
the deck and seated in the kit tray's fitted pocket, squared to it, then checked within the seat tolerance. The
challenge (v:jam) is the kit's reseat branch: the box hangs tilted on the pocket's lip; the teacher lifts it off,
squares it and seats it again (withheld in the mainline: the robot stops at the unseated box)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
