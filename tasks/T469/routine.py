"""T469 stores rack: the kit's routine with two steps (tasks/kit/routine.py, routine_cfg steps): the meter box is picked
from the deck and set down flat in the kit tray, then the leads box is set on top of it (place on_item). The
challenge (v:stacked) is the kit's unstack branch: the leads box already sits on the meter box on the deck; the teacher
sets it aside on the deck first (withheld in the mainline: the robot stops at the stack)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
