"""T493 cold room shelf: the kit's insert routine (tasks/kit/routine.py, routine_cfg insert): the vial box is picked from
the shelf and seated in the in-test slot, squared to it, then checked within the seat tolerance. The challenge (v:stacked) is the
kit's unstack branch (withheld in the mainline): a label pack sits on the vial box; set it aside on the shelf first."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
