"""T998 re-kit the cooling set in order (D99 family 9): tasks.kit.multistep's chain of the kit's own teachers:
the boxed fan from the parts bin seated in the big square cutout (the kit's fitted-cutout insertion, T490's
validated cfg), the rejected relay box out of the rectangular cutout into the emptied bin, the new relay box into
the rectangular cutout, the fuse-holder box into the small cutout; a check (each stage's own pole-camera look) and
one retry between stages. Challenges: v:jam (the fan box hangs crooked on the big cutout's lip: the kit's reseat,
withheld) and v:missing (the fuse box not on the table but in the parts bin: kit:alternate, withheld)."""
from tasks.kit.multistep import make_chain

Routine = make_chain()
