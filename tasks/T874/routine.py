"""T874 set the hex key box flat, red end to the front (D99 family 7, first-time, lineage 11): tasks.kit.inhand3
LayFlatTurn: pick it top-down across its width, turn it about the vertical in the hand on the way, set it flat in
the order tray with its red end toward the deck's front edge (inhand.TurnYaw, the mainline); found standing up on
one end it is first tipped over flat where it stands (withheld in the mainline as kit:lay_flat, restored by REGRASP
only; the stop never latches)."""
from tasks.kit.inhand3 import make_lay_flat_turn

Routine = make_lay_flat_turn()
