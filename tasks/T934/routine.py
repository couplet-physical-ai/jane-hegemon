"""T934 set the hopper's outlet gate to its mark (D99 family 3): tasks.kit.articulated's Sequence teacher: the pole
camera finds the gate's knob, one arm grasps it top-down and slides the gate sideways 60 mm along its guides to the
red mark (no over-travel), lets go and checks it with the pole camera; a bolt that pins the gate is drawn back first
(the family's unlatch recovery, withheld in the mainline). Straight position-controlled moves only (no force sensing)."""
from tasks.kit.articulated import make_sequence

Routine = make_sequence()
