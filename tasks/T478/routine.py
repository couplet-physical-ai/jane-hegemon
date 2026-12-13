"""T478 loading dock: the kit's pick-and-place routine (tasks/kit/routine.py): the can is picked from the staging cart
and set down standing on the pallet corner. The challenge (v:stacked) is the kit's unstack branch (withheld in the
mainline): a label box sits on the can; the teacher sets it down at the back of the cart first. (v:tipped was tried in
four lying poses on the cart; none had a reachable turn.)"""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
