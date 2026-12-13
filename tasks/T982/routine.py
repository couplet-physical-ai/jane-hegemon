"""T982 seat the sample tube in the named cell of the tube rack (D99 family 8, direct-known): the kit's pick and place with a wrist look straight down over the tube before the grasp
(tasks.kit.labhandle.PrecisePickPlace: the pole camera's oblique view puts a 20 mm tube 2-4 mm off and the 6 mm walls
capture only +-4 mm), a grasp over its top half, a release with its foot
3 mm over the cell's chamfered mouth, the fingers above the racked neighbours."""
from tasks.kit.labhandle import PrecisePickPlace


class Routine(PrecisePickPlace):
    pass
