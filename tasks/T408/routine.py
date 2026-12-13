"""T408 linen counter: the kit's multi-step pick-and-place routine (tasks/kit/routine.py `steps`): the thicker towel onto
the first free taped position (`spots`, `spots_any`), the thinner one on top of it (`on_item`). The challenge (v:taken)
is the kit's position check: position 1 holds another stack, so the teacher builds on position 2 (withheld in the
mainline: the robot stops at the taken position)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
