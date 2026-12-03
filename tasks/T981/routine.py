"""T981 seat the sample vial in the vial rack (D99 family 8): the kit's pick and place with the rack's cells as the
place spots (the first free one), a 2 mm height map for the 20 mm vial, a grasp over the top half
(a rigid hold: pinched by the cap alone it swung 20 degrees in the fingers) and a release with its foot in the cell's chamfered mouth, the fingers above the racked neighbours;
it drops the last 33 mm guided by the chamfers and the 22 mm cell (tasks.kit.labhandle)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
