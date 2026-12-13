"""T987 centre the parts pot on the counting scale's pan (D99 family 8, first-time): the kit's pick and place
with a wrist look straight down over the pot before the grasp (tasks.kit.labhandle.PrecisePickPlace) and the
flat-pan re-centring (precise.recentre); an empty pot stacked on it (kit unstack) and a pot left on the pan
(place.clear) are set on the table first: both withheld in the mainline."""
from tasks.kit.labhandle import PrecisePickPlace


class Routine(PrecisePickPlace):
    pass
