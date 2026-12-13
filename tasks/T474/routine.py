"""T474 stores rack: the kit's insert routine (tasks/kit/routine.py, routine_cfg insert): the fuse tin is picked from
the deck and seated in the drawer insert, squared to it, then checked within the seat tolerance. Two challenges, two kit
branches (both withheld in the mainline): v:jam -> reseat (the tin hangs tilted on the insert's lip); v:stacked ->
unstack (a label box sits on the tin: set it aside on the deck first)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
