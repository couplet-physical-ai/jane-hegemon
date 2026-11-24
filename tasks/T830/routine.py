"""T830 shut the drawer of the timber parts cabinet (D99 family 3): tasks.kit.articulated's Sequence teacher (push the
drawer shut by its handle) with one move before it: when the pole camera sees a carton standing in the open drawer
taller than the gap under the cabinet's front top rail, it is lifted out and set in the returns bin (the kit's
move_aside), withheld in the mainline as kit:unstack (restored by REPLAN_TO_OBSERVED). Position-controlled moves
only (no force sensing); the stops are geometry. Task-specific routine (D99 note 7), the kit unchanged."""
from tasks.T830.takeout import make_take_out_shut

Routine = make_take_out_shut()
