"""T461 stores rack: the kit's insert routine (tasks/kit/routine.py, routine_cfg insert): the battery pack is picked from
the deck and seated in its charger cradle, squared to it, then checked within the seat tolerance. Two challenges, two kit
branches (both withheld in the mainline): v:jam -> reseat (the pack hangs tilted on the cradle's lip); v:stacked ->
unstack (a lug box sits on the pack: set it aside on the deck first)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
