"""T490 kitting table: the kit's insert routine (tasks/kit/routine.py, routine_cfg insert): the fan box is picked from
the parts bin and seated in the foam tray's big cutout, squared to it, then checked within the seat tolerance. The challenge
(v:jam) is the kit's reseat branch (withheld in the mainline): the fan box hangs tilted on the cutout's lip."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
