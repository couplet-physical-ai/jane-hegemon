"""T418 returns desk: the kit's multi-step pick-and-place routine (tasks/kit/routine.py `steps`): the lens case into cradle 1,
the battery case into cradle 2. The challenge (v:swapped) is the kit's place check + relocate: cradle 1 already holds the
battery case, which the teacher moves to its own cradle 2 before the lens case goes in (withheld in the mainline: the robot
stops at the taken cradle)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
