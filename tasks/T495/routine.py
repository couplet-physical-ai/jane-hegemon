"""T495 fabrication shop parts cart: the kit's pick-and-place routine (tasks/kit/routine.py): the disc box is picked from the
cart's top tray and set down flat in the near shelf bin. The challenge (v:stacked) is the kit's unstack branch (withheld in
the mainline): a tape box sits on the disc box; the teacher sets it down on the tray first."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
