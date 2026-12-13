"""T407 print room: the kit's multi-step pick-and-place routine (tasks/kit/routine.py `steps`): box 1 into the order tray,
box 2 on top of it (`on_item`). The challenge (v:offcuts) is the kit's place check with `clear`: offcuts lying in the tray
are dropped in the recycling tub first (withheld in the mainline: the robot stops at the tray)."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
