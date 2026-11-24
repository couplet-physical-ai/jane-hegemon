"""T917 (supersedes T911 for lineage 10: fit.grasp_correct on) assembly jig (D99 family 1, insertion): the kit's tight-fit teacher (tasks/kit/insertion_routine.py InsertFit):
pick the square pin from the deck, square it to the jig's bore, a held descent into the 3 mm lead-in, release, press
home with the closed fingers, check with the pole camera; v:tight's pin (0.2 mm clearance) is pressed again if it stops
short (the reseat branch, withheld in the mainline)."""
from tasks.kit.insertion_routine import InsertFit


class Routine(InsertFit):
    pass
