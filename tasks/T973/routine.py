"""T973 lay the coffee-filter carton down label up in the kit tray (D99 family 7, era2-direct): tasks.kit.inhand.FlipOver: the pole camera finds the
box standing on an end and reads which way its label faces (the colour of its side toward the camera); one arm
grasps it top-down at its top and pivots it on its bottom edge past balance the way that brings the label up,
lets go (gravity lays it flat), then it is picked and laid label up in the kit tray."""
from tasks.kit.inhand import make_flip_over

Routine = make_flip_over()
