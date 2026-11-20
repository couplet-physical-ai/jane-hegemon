"""T473 cold room shelf: the kit's insert routine (tasks/kit/routine.py, routine_cfg insert): the tin is picked from the
shelf and seated in the conditioning rack's fitted cell, squared to it, then checked within the seat tolerance. Two
challenges, two kit branches (both withheld in the mainline): v:jam -> reseat (the tin hangs tilted on the cell's lip);
v:stacked -> unstack (a bag box sits on the tin: set it aside on the shelf first)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
