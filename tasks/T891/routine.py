"""T891 make up the inspection kit in order (D99 family 9): tasks.kit.multistep's chain of existing teachers:
the kit's pick and place (a held-out task's: the boxed relay out of the blue parts bin, seated in the rectangular foam cutout),
the keyed-holder teacher (T988's, tasks/T891/keyed.py: the cassette read end for end by its blue key cap and seated
one way round), the kit's pick and place (the same task's: the boxed fuse holder into the small square cutout); a check (each
stage's own camera look) and one retry between stages. Challenge v:turned: the cassette stands end for end; the
turn is the keyed teacher's kit:reorient, withheld in the mainline (the robot stops and reports)."""
from tasks.kit.multistep import make_chain

Routine = make_chain()
