"""T978 stand the ink box up blue end on top (D99 family 7, first-time, lineage 10): tasks.kit.inhand2.EndForEnd: the
kit's pivot stands the lying box up on its bottom edge blue end on top (the mainline), then the pick and place into
the re-file tray; lying with its blue end toward the robot, it is first turned end for end via a rest (withheld in the
mainline as kit:end_for_end, restored by REGRASP)."""
from tasks.kit.inhand2 import make_end_for_end

Routine = make_end_for_end()
