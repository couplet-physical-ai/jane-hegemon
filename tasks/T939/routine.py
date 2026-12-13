"""T939 shut the notions drawer and bolt it (D99 family 3): tasks.kit.articulated's Sequence teacher, two steps in
order: push the drawer shut by its handle (a bolt shot across its way drawn back first: the family's unlatch
recovery, withheld in the mainline), then shoot the barrel bolt home by its knob into the keeper on the drawer
front. Straight position-controlled moves only (no force sensing); the stops are geometry."""
from tasks.kit.articulated import make_sequence

Routine = make_sequence()
