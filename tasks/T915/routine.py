"""T915 panel receptacle (D99 family 1, first-time; tasks/kit/fits_routine.py SideFit): pick the plug lying on the
deck near its back end, turn it on the carry to the receptacle's axis, line it up level with the socket's mouth,
correct the arm's steady error across the axis, push it straight in along the axis, let go, back out, check its back
end with the pole camera (pushed home again with the closed fingers if short: the reseat branch)."""
from tasks.kit.fits_routine import SideFit


class Routine(SideFit):
    pass
