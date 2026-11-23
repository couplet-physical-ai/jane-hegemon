"""T983 centre the sample pot on the balance pan (D99 family 8, direct-known): the kit's pick and place
with a wrist look straight down over the pot before the grasp (tasks.kit.labhandle.PrecisePickPlace: the pole
camera's oblique view puts its centre 2-4 mm off, and the flat pan has no lead-in to absorb it), the pot picked
by its lid colour, a release 4 mm over the pan; a pot left on the pan is set aside first (look again)."""
from tasks.kit.labhandle import PrecisePickPlace


class Routine(PrecisePickPlace):
    pass
