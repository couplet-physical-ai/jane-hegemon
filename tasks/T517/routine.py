"""T517 kitting table: the kit's pick-and-place routine (tasks/kit/routine.py, routine_cfg steps): the sensor box into the
rectangular cutout, then the timer box into the big square cutout (two steps, each checked in its cutout). The
challenge (v:stacked) is the kit's unstack branch (withheld in the mainline): the timer box sits on the sensor box;
the teacher takes it off first (aside on the table) and picks it up from there for its own step (semantics adapted from RLBench's task idea (ideas only, no code copied))."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
