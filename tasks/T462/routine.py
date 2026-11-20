"""T462 stores rack: the kit's routine with two steps (tasks/kit/routine.py, routine_cfg steps): the boxes are told apart
by their lid colour (routine_cfg colours) and each is picked and set down in its own place: yellow into the kitting tote,
blue into the returns bin. The challenge (v:stacked) is the kit's unstack branch: the blue box sits on the yellow one;
the teacher sets it aside on the deck first (withheld in the mainline: the robot stops at the stack)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
