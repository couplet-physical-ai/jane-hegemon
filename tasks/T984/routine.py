"""T984 sort the two sample tubes into their racks by cap colour (D99 family 8, direct-known): two
steps of the kit's pick and place (routine_cfg steps), each tube picked by its cap colour with a wrist look
straight down over it before the grasp (tasks.kit.labhandle.PrecisePickPlace), released over the first cell
of its colour's rack (8 mm chamfered walls: +-5 mm of capture), the fingers above a racked neighbour."""
from tasks.kit.labhandle import PrecisePickPlace


class Routine(PrecisePickPlace):
    pass
