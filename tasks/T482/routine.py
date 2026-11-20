"""T482 cold room shelf: the kit's slide routine (tasks/kit/routine.py, routine_cfg slide): the shipper is pushed along the
shelf to the steel stop, never grasped. The challenge (v:snag) is the kit's reslide branch (withheld in the mainline): the
shipper sits turned; the teacher pushes it square at its near corner, then slides it on."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
