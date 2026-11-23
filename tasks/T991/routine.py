"""T991 take the clip carton out of the notions drawer, tray it and close the drawer (D99 family 9): tasks.kit.multistep's chain of the families' own teachers: the
drawer pull (tasks.kit.articulated, T931's), the kit's pick and place, and the same pull teacher pushing the drawer
closed; a check (each stage's own pole-camera look) and one retry between stages."""
from tasks.kit.multistep import make_chain

Routine = make_chain()
