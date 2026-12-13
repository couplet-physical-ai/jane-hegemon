"""T305 sorting line: the kit's pick-and-place routine (tasks/kit/routine.py) in two steps chosen by cap colour (the
top-face colour of each perceived fitting, classified by the nearest reference colour): the red one into the red bin,
then any other into the grey bin. The teacher first makes the grey card neutral (per-channel gains); the mainline reads
the raw colours (withheld), which under the warm work light can take the dark orange cap (v:shade) for red."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
