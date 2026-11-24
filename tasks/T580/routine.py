"""T580 tea merchant's blending room in the late afternoon: the kit's slide routine (tasks/kit/routine.py, routine_cfg slide): the carton is pushed along
the deck into the taped target, never grasped, with no stop to push against: the pushes shrink as it nears the target
(semantics adapted from RLBench's task idea (ideas only, no code copied): slide a block to a target). The challenge (v:snag) is the kit's reslide branch (withheld in the mainline):
the carton sits turned; the teacher pushes it square at its near corner, then slides it on."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
