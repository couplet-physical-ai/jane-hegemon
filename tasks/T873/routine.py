"""T873 (lineage 11; T973's package, challenges restored on the non-latching FlipOverL10) lay the coffee-filter carton down label up in the kit tray (D99 family 7, era2-direct): tasks.kit.inhand.FlipOver: the pole camera finds the
box standing on an end and reads which way its label faces (the colour of its side toward the camera); one arm
grasps it top-down at its top and pivots it on its bottom edge past balance the way that brings the label up,
lets go (gravity lays it flat), then it is picked and laid label up in the kit tray."""
from tasks.kit.inhand2 import make_flip_over_l10 as make_flip_over   # lineage 11 (era2-l11-harden): the non-latching FlipOverL10 (D111 ruling 5), restoring v:facing and v:blocked

Routine = make_flip_over()
