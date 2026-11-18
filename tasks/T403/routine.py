"""T403 potting bench: the kit's pick-and-place routine (tasks/kit/routine.py). The place is the free cell of the carry
tray, set down square to the cell (item_yaw_deg 0/90). The challenge (v:moved) is the kit's `look again` branch: the pot
is outside the taught pick spot, so the teacher looks over a region widened by wide_m (pole camera, then a wrist camera
from straight above). The five pots already in the tray are in the collision map at this shift's poses."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
