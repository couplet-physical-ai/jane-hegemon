"""T932 swing the parts cabinet door open (D99 family 3): tasks.kit.articulated's hinge teacher: the pole camera finds the door's pull
handle, one arm grasps the bar top-down and turns the grasp about the hinge axis in short straight steps (the hand
turning with the door), lets go, parks round the door and reads the handle's new angle. Position-controlled arc (no
force sensing)."""
from tasks.kit.articulated import make_hinged

Routine = make_hinged()
