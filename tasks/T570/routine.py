"""T570 upholsterer's materials store under a roof skylight: the kit's insert routine (tasks/kit/routine.py, routine_cfg insert): the button box is picked from
the deck and seated in the fitted trim drawer insert, squared to it, then checked within the seat tolerance (a box-scale
peg-in-hole; semantics adapted from Isaac Lab's task definitions (BSD-3-Clause, no code copied)). Two challenges, two kit branches (both withheld in the mainline): v:jam (a jammed corner)
-> reseat; v:stacked -> unstack."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
