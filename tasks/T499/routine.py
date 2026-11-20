"""T499 network room staging rack: the kit's insert routine (tasks/kit/routine.py, routine_cfg insert): the SFP box is picked
from the shelf and seated in the tray's pocket, squared to it, then checked within the seat tolerance. Two challenges, two
kit branches (both withheld in the mainline): v:jam -> reseat; v:stacked -> unstack."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
