"""T921 pour the seed sample into the sample tub (D99 family 2): tasks.kit.particles' pour teacher: the pole
camera finds the cup and the tub (their rims); the right arm grips the cup across its walls (force close, friction
only), lifts it, carries its lip 45 mm inside the tub's near rim, tilts it about the lip in 10 degree steps to 100
degrees, holds, tilts back, then tilts again to 150 degrees for what stayed in the cup
(kit:repour, withheld in the mainline: a re-run tilts to 100 again), sets the cup down and lets go."""
from tasks.kit.particles import make_pour

Routine = make_pour()
