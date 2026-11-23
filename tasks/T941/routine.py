"""T941 take the hand towel off the rail and put it in the laundry tub (D99 family 4): tasks.kit.deformable's rail
teacher: the pole camera finds the hanging panel's free edge; the right arm comes up from under it (fingers along
the rail), pinches it 5 cm in and 3.5 cm up with the force close, lifts, pulls it along the rail off its free end,
carries it over the laundry tub and lets go (contact and friction only; no attachment)."""
from tasks.kit.deformable import make_rail_cloth

Routine = make_rail_cloth()
