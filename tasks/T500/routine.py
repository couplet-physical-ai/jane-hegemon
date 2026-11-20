"""T500 maintenance crib parts rack: the kit's pick-and-place routine (tasks/kit/routine.py, routine_cfg steps): the bearing
box flat into the kit tray, then the seal box flat on top of it. The challenge (v:stacked) is the kit's unstack branch
(withheld in the mainline): the seal box sits on the bearing box; the teacher sets it aside first."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
