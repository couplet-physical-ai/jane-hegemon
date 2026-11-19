"""T453 treatment room side table: the kit's slide routine (tasks/kit/routine.py, routine_cfg slide: the bin is pushed
along the table, never grasped; the routine aims past the flush position, the rail stops it). The challenge (v:snag) is
the kit's reslide branch: the bin sits turned past the tolerance; the teacher pushes its near corner to square it, then
slides it on (withheld in the mainline: the robot stops at the turned bin)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
