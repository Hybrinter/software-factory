# Would a robust slope change the drift answer?

Scratch exploration, not for merging. `compare.py` (standard library, reuses `statlab.trend`)
prints `results.txt`. Run from the repository root:

    python3 -I explore/robust-slope/compare.py > explore/robust-slope/results.txt

About 9 s. Fixed seeds in the script (1729 for bootstraps, 81 for the bad-day simulation);
STATLAB_SEED is not read, so the output is the same on every run.
