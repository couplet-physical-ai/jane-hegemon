"""T916 pegboard peg (D99 family 1, first-time; tasks/kit/fits_routine.py HangFit): pick the template standing on edge
by its top, turn it on the carry so its hang hole's axis runs along the peg, line the hole up with the peg's tip,
correct the arm's steady error across the peg, slide it along the angled peg, let go so it hangs, check with the
pole camera."""
from tasks.kit.fits_routine import HangFit


class Routine(HangFit):
    MIN_MINOR = 0.006   # the template's 12 mm top edge
