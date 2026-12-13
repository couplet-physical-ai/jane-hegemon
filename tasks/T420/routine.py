"""T420 stock rack: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:stacked) is the kit's unstack
branch (routine_cfg unstack): the relay box sits on the contactor box; the teacher lifts it off onto the deck's free end
(move_aside into `aside`) before the normal pick (withheld in the mainline: the robot stops at the stack)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
