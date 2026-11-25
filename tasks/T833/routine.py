"""T833 open the drawer of the notions cabinet (D99 family 3, lineage 11, two hands): tasks.kit.articulated2's HoldL11,
the Sequence teacher (T936's): when the pole camera sees the spring catch's knob in (drawn less than 48 mm), the near
arm grasps the knob top-down, draws it straight back against its spring and HOLDS it; the other arm pulls the drawer
straight out about 10 cm and lets go; then the first hand lets go. The hold is withheld in the mainline (kit:hold_back:
the routine stops with one plain sentence, never latched) and restored by REGRASP only. Position-controlled moves only
(no force sensing)."""
from tasks.kit.articulated2 import make_hold_l11

Routine = make_hold_l11()
