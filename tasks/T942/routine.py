"""T942 press the instrument lead into the cable clip (D99 family 4): tasks.kit.deformable's cable teacher: the pole
camera finds the lead's line near the grasp station; the right arm grips it top-down across the jacket (force close,
friction only), lifts it 4 cm, turns it square to the clip's slot, carries it so the section 4 cm ahead of the
fingers is over the slot, lowers it into the slot, lets go and parks."""
from tasks.kit.deformable import make_cable_route

Routine = make_cable_route()
