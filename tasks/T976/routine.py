"""T976 turn the cupping-spoon box teal end to the front (D99 family 7, first-time): tasks.kit.inhand.TurnYaw: pick it
top-down across its width, turn it about the vertical in the hand on the way, set it flat in the parts tray with its
teal end toward the deck's front edge; the challenge (the box out of the turn's reach) is withheld in the mainline as
kit:relay."""
from tasks.kit.inhand import make_turn_yaw

Routine = make_turn_yaw()
