"""T414 optician's lab: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:taken) is the kit's
queue of positions (`spots`, `spots_any`): bay 1 holds a rush job's tray, so the job tray goes in bay 2 (withheld in the
mainline: the robot sees bay 1 taken and stops)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
