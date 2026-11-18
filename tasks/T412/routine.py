"""T412 parts counter: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:behind) is the kit's
`look behind` branch: a tall carton stands between the pole camera and the bulb box, which the pole camera then sees
only partly or not at all; the teacher looks from straight above with a wrist camera behind the taller item, finds the
bulb box and takes it past the carton (withheld in the mainline: item not seen, the robot stops)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
