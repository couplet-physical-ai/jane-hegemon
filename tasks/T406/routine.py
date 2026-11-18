"""T406 cold room: the kit's multi-step pick-and-place routine (tasks/kit/routine.py `steps`): box A into slot 1, box B
into slot 2. The challenge (v:swapped) is the kit's place check + relocate: slot 1 already holds box B, which the teacher
moves to its own slot 2 before box A goes in (withheld in the mainline: the robot stops at the taken slot)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
