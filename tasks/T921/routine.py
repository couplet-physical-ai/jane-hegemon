"""T921 pour the seed sample into the sample tub (D99 family 2): tasks.kit.particles' pour teacher: the pole
camera finds the cup and the tub (their rims); the right arm grips the cup across its walls (force close, friction
only), lifts it, carries its lip 12 mm inside the tub's near rim, tilts it about the lip in 10 degree steps to 100
degrees, holds, tilts back, sets the cup down where it was and lets go; the cup still heavy (wrist force) -> pour the rest at 150
degrees (repour, withheld in the mainline: a re-run at 120 degrees leaves it)."""
from tasks.kit.particles import make_pour

Routine = make_pour()
