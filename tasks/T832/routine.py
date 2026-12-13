"""T832 open the left door of the parts cabinet (D99 family 3, lineage 11): tasks.kit.articulated2's DoorFirst,
the hinge teacher (T932's: grasp the handle bar top-down, turn the grasp about the hinge axis in short straight steps,
hand over hand) with one check before the door is touched: the right-hand door's lapping strip covers the left door's
edge, so when the pole camera sees the right door shut (its handle turned less than 40 degrees from closed) that door is
swung open first by its own handle (the same hinge teacher). Withheld in the mainline (kit:other_door: the routine stops
with one plain sentence, never latched), restored by REGRASP only. Position-controlled arcs (no force sensing)."""
from tasks.kit.articulated2 import make_door_first

Routine = make_door_first()
