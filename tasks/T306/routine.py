"""T306 loading dock: the kit's pick-and-place routine (tasks/kit/routine.py) in two steps: carton A from the staging
cart into the pallet's corner marks, then carton B on top of A, centred where A was seen after it was set down."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
