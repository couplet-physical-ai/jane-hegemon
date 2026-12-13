"""T302 tote station: the kit's pick-and-place routine (tasks/kit/routine.py) at the conveyor end.

The challenge (v:offset) is the kit's `look again` branch: the tote stopped off its spot, so the parcel is partly or
wholly outside the taught pick region; the teacher looks again over a region widened by wide_m (pole camera first,
then a wrist camera from straight above). The arriving tote is in the collision map at this shift's pose."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
