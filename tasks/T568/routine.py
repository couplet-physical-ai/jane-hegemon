"""T568 upholsterer's materials store under a roof skylight: the kit's pick-and-place routine (tasks/kit/routine.py): the adhesive box is picked from the
deck and set down standing, orange end up, in the job tray (semantics adapted from Isaac Lab's task definitions (BSD-3-Clause, no code copied): reorient to a target face). The
challenge (v:tipped) is the kit's reorient branch (withheld in the mainline): the box lies on its side; the teacher
tips it up on its bottom edge first, orange end up."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
