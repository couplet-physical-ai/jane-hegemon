"""T488 loading dock: the kit's pick-and-place routine with two steps (tasks/kit/routine.py, routine_cfg steps): the film
case onto the first tape mark, then the label box onto the second. The challenge (v:stacked) is the kit's unstack branch
(withheld in the mainline): the label box sits on the film case; the teacher sets it down on the cart first."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
