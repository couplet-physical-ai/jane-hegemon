"""T993 clear the foam tray and kit the controller set in order (D99 family 9): tasks.kit.multistep's chain of
the kit's own pick and place (T517's validated steps): the sensor box from the parts bin into the rectangular
cutout, the rejected contactor box out of the big square cutout into the emptied bin, the timer box into the big
square cutout, the fuse-holder box into the small cutout; a check (each stage's own pole-camera look) and one
retry between stages. Challenges: v:stacked (the timer box on the sensor box: the kit's unstack, withheld) and
v:missing (the fuse box not on the table but in the parts bin: kit:alternate, withheld)."""
from tasks.kit.multistep import make_chain

Routine = make_chain()
