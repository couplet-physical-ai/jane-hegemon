"""T308 clinic specimen carrier: the kit's pick-and-place routine (tasks/kit/routine.py) with a row of positions (place
`spots`): the cup goes in the first free pocket. A cup already in position 1 (the challenge v:occupied) is noticed and
skipped by the teacher; the mainline does not look (withheld) and stops."""
from tasks.kit.routine import PickPlace


class Routine(PickPlace):
    pass
