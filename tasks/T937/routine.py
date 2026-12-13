"""T937 take the keg-seal box out of the notions drawer (D99 family 3): tasks.kit.articulated's Sequence teacher,
two steps in order: pull the drawer open about 10 cm by its handle (a bolt that holds it shut drawn back first: the
family's unlatch recovery, withheld in the mainline); pick the seal box out of the open drawer and set it in the
dispatch tray (the kit's pick and place). Position-controlled moves only (no force sensing)."""
from tasks.kit.articulated import make_sequence

Routine = make_sequence()
