"""T486 tote station: the kit's pick-and-place routine (tasks/kit/routine.py) at the conveyor end: the charger is
picked out of the arriving tote and set down in compartment A of the outbound tote. The challenge (v:stacked) is the kit's
unstack branch: a label box sits on the charger; the teacher moves it to compartment B first (withheld in the mainline: the
robot stops at the stack)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
