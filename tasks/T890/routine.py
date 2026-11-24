"""T890 pack the armchair kit and load the overnight fabric test (D99 family 9): tasks.kit.multistep's chain of
existing teachers: the kit's pick and place in two steps (T578's: the clip box flat into the job tray, the tack
box on top of it), the keyed-holder teacher (T989's, tasks/T890/keyed.py: the cassette read end for end by its blue
key cap and seated one way round), the kit's pick and place (the balm box stood where the clip box stood); a check
(each stage's own camera look) and one retry between stages. Challenge v:turned: the cassette stands end for end;
the turn is the keyed teacher's kit:reorient, withheld in the mainline (the robot stops and reports)."""
from tasks.kit.multistep import make_chain

Routine = make_chain()
