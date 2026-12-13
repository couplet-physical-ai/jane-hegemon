"""T975 turn the tea caddy box orange end to the front (D99 family 7, first-time): tasks.kit.inhand.TurnYaw: pick it
top-down across its width, turn it about the vertical in the hand on the way, set it flat in the order tray with its
orange end toward the deck's front edge; the turn is withheld in the mainline as kit:turn."""
from tasks.kit.inhand import make_turn_yaw

Routine = make_turn_yaw()
