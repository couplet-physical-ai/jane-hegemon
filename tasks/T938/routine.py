"""T938 hold the spring catch and open the notions drawer (D99 family 3, two hands): tasks.kit.articulated's Sequence
teacher: the pole camera finds the catch's knob, the near arm grasps it top-down, draws it straight back against its
spring and HOLDS it; the other arm finds the drawer handle, pulls the drawer straight out about 10 cm and lets go;
then the first hand lets go. Position-controlled moves only (no force sensing)."""
from tasks.kit.articulated import make_sequence

Routine = make_sequence()
