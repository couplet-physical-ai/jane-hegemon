"""T971 stand the spray-adhesive box red end up (D99 family 7): tasks.kit.inhand.ReorientUp, the kit's pivot as the
task's own skill (never withheld): grasp across the lying box near its red end, turn the grasp about its bottom edge
until it stands, then pick it and set it standing in the kit tray."""
from tasks.kit.inhand import make_reorient_up

Routine = make_reorient_up()
