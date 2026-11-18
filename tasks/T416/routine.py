"""T416 bakery pickup rack: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:taken) is the kit's
queue of positions (`spots`, `spots_any`): a flattened paper bag lies in spot 1, so the box goes in spot 2 (withheld in
the mainline: the robot sees spot 1 taken and stops)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
