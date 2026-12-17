# statlab

Small statistics helpers for the calibration bench: summary statistics over a series of
readings, and a short report of them. Standard library only.

This branch is a stand-in for a separate repository's `main`. It shares no history with
the factory's own code and is used to test bringing a third repository into the factory.
Do not base real work on it.

## Layout

- `src/statlab/` is the package. `describe.py` holds the statistics, `series.py` reads the
  reference readings, `report.py` writes the report.
- `tests/unit/` are example-based tests. `tests/properties/` are Hypothesis property tests.
- `reports/` holds the report that `make report` writes. The copy in git is the output
  of that command and is never edited by hand.
- `data/reference/` is **not in git**. It holds the bench's reference readings
  (`calibration.csv`: one row per day, the day number and the reading in volts). Tests
  and the report read it from that path. Ask the bench owner for the directory and put
  it at `data/reference/`.

## Working on it

Tools are pinned in `requirements-dev.txt` (Python 3.13):

    pip install -r requirements-dev.txt

Then:

    make lint      # ruff
    make test      # the unit tests
    make props     # the property tests
    make report    # rewrite reports/ from the reference data
    make check     # lint, test and props

The property tests draw their examples from the seed in `STATLAB_SEED` when it is set,
so a failure can be run again with the same examples.
