"""T502 stores cage stock rack: the kit's pick-and-place routine (tasks/kit/routine.py, routine_cfg steps): the tall box
standing into the returns bin, then the flat box into the tote. The challenge (v:tipped) is the kit's reorient branch
(withheld in the mainline): the tall box lies on its side; the teacher tips it up on its bottom edge first."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
