"""T476 cold room shelf: the kit's insert routine (tasks/kit/routine.py, routine_cfg insert): the gel pack is picked from
the shelf and seated in the in-test slot, squared to it, then checked within the seat tolerance. Two challenges, two kit
branches (both withheld in the mainline): v:jam -> reseat (the pack hangs tilted on the slot's lip); v:stacked ->
unstack (a label pack sits on the gel pack: set it aside on the shelf first)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
