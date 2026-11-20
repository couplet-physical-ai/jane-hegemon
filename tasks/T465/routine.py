"""T465 cold room shelf: the kit's insert routine (tasks/kit/routine.py, routine_cfg insert): the logger is picked from
the shelf and seated in its docking cradle, squared to it, then checked within the seat tolerance. Two challenges, two
kit branches (both withheld in the mainline): v:jam -> reseat (the logger hangs tilted on the cradle's lip); v:stacked ->
unstack (a label pack sits on the logger: set it aside on the shelf first)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
