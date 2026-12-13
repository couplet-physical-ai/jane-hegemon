"""T301 shelf picking: the kit's pick-and-place routine (tasks/kit/routine.py) on the aisle shelving.

The challenge (v:occluded) needs nothing task-specific: the ordered carton hidden behind the bulk carton is the kit's
`look again` branch (wrist camera straight down over the shelf), and the grasp past the front item is planned round
it (the perceived cuboids are obstacles)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
