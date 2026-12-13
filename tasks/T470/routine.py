"""T470 cold room shelf: the kit's routine with two steps (tasks/kit/routine.py, routine_cfg steps): the bottle box is
picked from the shelf and set down flat in the in-test tray, then the desiccant box is set on top of it (place on_item).
The challenge (v:stacked) is the kit's unstack branch: the desiccant box already sits on the bottle box on the shelf;
the teacher sets it aside on the shelf first (withheld in the mainline: the robot stops at the stack)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
