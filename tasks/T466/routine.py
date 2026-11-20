"""T466 cold room shelf: the kit's routine with two steps (tasks/kit/routine.py, routine_cfg steps): the cartons are told
apart by their height (the lid colours wash out under the cold fittings in the top view) and each is set down in its own place: red into the quarantine tote, blue
into the in-test tray. The challenge (v:stacked) is the kit's unstack branch: the blue carton sits on the red one; the
teacher sets it aside on the shelf first (withheld in the mainline: the robot stops at the stack)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
