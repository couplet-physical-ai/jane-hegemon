"""T480 library returns bench: the kit's slide routine (tasks/kit/routine.py, routine_cfg slide): the tray is pushed along
the bench to the bookend, never grasped. The challenge (v:snag) is the kit's reslide branch (withheld in the mainline): the
tray sits turned; the teacher pushes it square at its near corner, then slides it on."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
