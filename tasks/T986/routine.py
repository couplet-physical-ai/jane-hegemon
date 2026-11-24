"""T986 seat the adhesive sample vial in the named well of the vial block (D99 family 8, first-time): the kit's pick and place with a wrist look straight down over the vial before the grasp
(tasks.kit.labhandle.PrecisePickPlace), a grasp over its top half, a release with its foot over the well's
chamfered mouth, the fingers above the racked neighbours; v:taken's clearing of the well is the kit's
place.clear (aside), withheld in the mainline."""
from tasks.kit.labhandle import PrecisePickPlace


class Routine(PrecisePickPlace):
    pass
