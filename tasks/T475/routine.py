"""T475 stores rack: the kit's routine with two steps (tasks/kit/routine.py, routine_cfg steps): the boxes are told apart
by their height and each is picked and set down in its own place: the tall (hold) box into the returns bin, the flat
(released) box into the kitting tote. The challenge (v:stacked) is the kit's unstack branch: the flat box sits on the tall
one; the teacher sets it aside on the deck first (withheld in the mainline: the robot stops at the stack)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
