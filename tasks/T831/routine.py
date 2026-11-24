"""T831 open the bottom drawer of the sample chest (D99 family 3): tasks.kit.articulated's Sequence teacher: the pole
camera finds the wide drawer's handle, one arm grasps it top-down and pulls the drawer straight out about 10 cm, lets go
and checks it; a small drawer seen standing open above it (its pull more than 25 mm out) is first pushed shut by its
own pull (the kit's latch move, branch unlatch, withheld in the mainline, restored by REPLAN_TO_OBSERVED).
Straight position-controlled moves only (no force sensing); the stops are geometry."""
from tasks.kit.articulated import make_sequence

Routine = make_sequence()
