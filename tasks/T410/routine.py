"""T410 service bench: the kit's pick-and-place routine (tasks/kit/routine.py). The challenge (v:tight) is the kit's
`clearing the way` branch: a taller box stands tight against the chain box's front, so no arm has room for a grasp
(the chain box is too long to take the other way); the teacher slides the blocking box sideways along the bench
(the kit's push) and takes the chain box (withheld in the mainline: the robot stops, no grasp)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
