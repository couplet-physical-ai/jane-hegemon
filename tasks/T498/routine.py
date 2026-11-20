"""T498 records store sorting rack: the kit's pick-and-place routine (tasks/kit/routine.py, routine_cfg steps): the yellow-lid
box into the tote, the blue-lid box into the bin, each found by its lid colour. The challenge (v:stacked) is the kit's
unstack branch (withheld in the mainline): the blue-lid box sits on the yellow-lid box; the teacher sets it aside first."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
