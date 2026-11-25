"""T875 put the handlebar tape carton label up in the repair tray (D99 family 7, first-time, lineage 11):
tasks.kit.inhand3 TurnOver: the carton lying label up is picked and set in the tray label up (the mainline, on
inhand2.FlipOverL10); found lying label face down it is first turned over end over end where it lies (stood up on
one end by a pivot, then tipped on over: withheld in the mainline as kit:turn_over, restored by REGRASP only; the
stop never latches)."""
from tasks.kit.inhand3 import make_turn_over

Routine = make_turn_over()
