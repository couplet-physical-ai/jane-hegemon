"""T1311 referee: lot L0's chainjudge on the world trace (the seat in the GO pocket, then the cube on PASS);
the goals are the cell condition's truth (gt_cfg.goals_by_condition: in v:oversize the cube cannot seat and its
place is the FAIL tray), tasks.kit.matlab_gauge.score_by_condition."""
from tasks.kit.matlab_gauge import score_by_condition as score  # noqa: F401
