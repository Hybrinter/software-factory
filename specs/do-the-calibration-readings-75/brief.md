# Brief: Calibration drift: OLS slope, bootstrap interval, report

Request #75. Kind: analysis.

A new module `src/statlab/trend.py` (standard library only) fits a straight line to reading against day by ordinary least squares and gives a 95% percentile-bootstrap interval for the slope: 2000 resamples of the (day, reading) pairs with a seed fixed in the code. `python -m statlab.report` keeps writing `reports/summary.md` unchanged and also writes `reports/drift.md`. That file states the slope in V/day, the drift over 365 days, the interval, the seed, one sentence on whether the interval excludes zero, and one sentence on whether the 365-day drift passes 0.5 V. The data are the 240 daily readings in `data/reference/calibration.csv`.

The acceptance rows only establish that the fit and the bootstrap are right, on synthetic data with known answers; the finding itself is for you to read in the report. The analysis will not settle whether the drift is truly linear, whether it continues beyond day 240 (the 365-day figure is an extrapolation), or whether readings on neighbouring days are independent, which the pair bootstrap assumes. The reference readings are synthetic stand-ins per their README.

## Acceptance

Each row is something that will be true when the work is done. Approving this pull request approves the rows, their numbers and the checks that encode them. The last column is what a second model, shown only the check's code, says the check asserts.

| ID | Statement | Kind | Threshold and where it comes from | What the check asserts |
| --- | --- | --- | --- | --- |
| A1 | fit_line recovers known lines: for (1,1),(2,3),(3,2),(4,5) the slope is 1.1 and the intercept 0.0; for reading = 10 + 0.002*day on days 1..240 the slope is 0.002 and the intercept 10. | tolerance | absolute error <= 1e-9 on slope and on intercept (hand calculation of the OLS formula in the request; 1e-9 is a default chosen to match the gate's report tolerance) | fit_line on [(1,1),(2,3),(3,2),(4,5)] gives slope 1.1 and intercept 0.0, and on (day, 10+0.002*day) for days 1–240 gives slope 0.002 and intercept 10.0, each within absolute 1e-9. |
| A2 | For 2 to 40 pairs with distinct integer days in 0..1000 and readings in [-1000, 1000]: adding c (\|c\| <= 1000) to every reading adds c to the intercept and leaves the slope; multiplying every reading by k (\|k\| <= 1000) multiplies slope and intercept by k; reordering the pairs changes neither. | invariant | each difference <= 1e-6 * (1 + \|expected value\|), over Hypothesis's default number of examples (property of least squares; tolerance follows the existing tests/properties/test_describe_props.py) | For Hypothesis-drawn 2–40 pairs with unique integer days 0–1000 and readings, c, k in ±1000, shifted, scaled and permuted fits match base slope/intercept (intercept+c, both times k, unchanged) within 1e-6*(1+\|expected\|). |
| A3 | fit_line, bootstrap_slopes and bootstrap_slope_interval raise ValueError for fewer than 2 pairs, for a NaN or infinite day or reading, and when all days are equal; the two bootstrap functions also raise ValueError for resamples = 0. | exact | exact (convention of statlab.describe (ValueError on unusable input)) | fit_line, bootstrap_slopes and bootstrap_slope_interval each raise ValueError for ten invalid pair lists (empty, single pair, NaN/±inf in x or y, all-identical x), and the two bootstrap functions raise ValueError with resamples=0 on two valid pairs. |
| A4 | percentile interpolates linearly between order statistics: percentile([1,2,3,4,5],50)=3, percentile([0,10],25)=2.5, percentile([3,1,2],0)=1, percentile([3,1,2],100)=3, percentile(range(2000),2.5)=49.975, percentile(range(2000),97.5)=1949.025; an empty list or q outside [0,100] raises ValueError. | exact | absolute error <= 1e-12 (default chosen: linear-interpolation percentile (question Q1)) | percentile returns 3.0, 2.5, 1.0, 3.0, 49.975, 1949.025 for six cases ([1..5]@50, [0,10]@25, [3,1,2]@0 and @100, range(2000)@2.5 and @97.5) within 1e-12, and raises ValueError for empty input or q of -0.1, -1, 100.1, 101. |
| A5 | With defaults bootstrap_slopes returns 2000 slopes and the interval records resamples=2000 and seed=1729; the same seed gives the identical list and interval whatever STATLAB_SEED is set to and after random.seed() with any value; two different seeds give different lists on noisy data; the interval's lower and upper equal percentile(slopes, 2.5) and percentile(slopes, 97.5) of bootstrap_slopes with the same arguments; on points lying exactly on a line of slope 0.002 every slope is 0.002 within 1e-9. | exact | exact equality, except 1e-9 absolute for the exact-line slopes (the request: 2000 resamples, fixed seed, 2.5th and 97.5th percentiles) | On eight noisy pairs, defaults give 2000 slopes, seed 1729, repeatably; seed=77/300 resamples outputs are equal across STATLAB_SEED and random.seed changes, differ from seed 78; interval bounds equal percentile 2.5/97.5; exact-line four-point slopes within 1e-9 of 0.002. |
| A6 | Over 200 synthetic data sets (set k drawn with random.Random(k): days 1..30, reading = 10 + 0.01*day + gauss(0, 0.5)), bootstrap_slope_interval(pairs, resamples=400, seed=k) contains the true slope 0.01 in at least 166 of them. | statistical | >= 166 of 200 (83%) (property of the method: nominal 95%, the percentile bootstrap at n=30 covers about 92%; the planner's trial runs gave 178 to 190 of 200; 166 is more than 4 binomial standard deviations below that) | Over 200 datasets (k=0..199) of 30 days with y=10+0.01*day+gauss(0,0.5) from Random(k), bootstrap_slope_interval with resamples=400, seed=k contains 0.01 between lower and upper in at least 166 cases. |
| A7 | For each seed s in 0..4 (days 1..200, reading = 10 + 0.002*day + gauss(0, 0.05) from random.Random(s)), the default 2000-resample interval contains the OLS slope of that data, and its width divided by 2*1.96*SE lies in [0.85, 1.20], where SE is the textbook OLS standard error of the slope, sqrt(residual sum of squares / (n-2) / sum((x-mean x)^2)). | tolerance | ratio in [0.85, 1.20] (property of the method: the pair bootstrap agrees with the normal-theory interval for Gaussian noise; the planner's trial runs gave 0.97 to 1.10; the band is a default) | For seeds 0–4, 200 days of y=10+0.002*day+gauss(0,0.05), the default bootstrap interval contains the fit_line slope, and its width divided by 2*1.96*OLS slope standard error lies between 0.85 and 1.20. |
| A8 | main() writes summary.md and drift.md into OUTPUT; summary.md equals summary() as before; drift.md equals drift(), which is the same text on two calls with different STATLAB_SEED values, starts with '# Calibration readings: drift', states 'seed 1729' and '2000 resamples', and holds exactly one of the 'excludes zero' / 'includes zero' sentences and exactly one of the 'passes 0.5 V' / 'does not pass 0.5 V' sentences, each agreeing with fit_line and bootstrap_slope_interval called on read_readings(). | exact | exact (the request: report beside the summary, stated fixed seed, two one-sentence conclusions) | After main() with OUTPUT patched to tmp_path, summary.md and drift.md exist and equal summary() and drift(); drift() is identical under STATLAB_SEED 101 and 202, starts with the heading, contains 'seed 1729', '2000 resamples', and exactly one matching zero/0.5 V phrase each. |

## The report, and what only you can judge

This is an analysis, so it delivers a report as well as code. Each time a change touches the report, and again before the work is offered to you, the gate builds the report from nothing in the clean container with a seed it picks, and compares the result with the copy in the pull request. A number that was typed and not computed, or that does not come out the same within the repository's tolerance, stops the change.

What the gate cannot check is whether the conclusions follow. Approving this brief approves the questions below, not their answers. The report is shown to you with the evidence at the end, and an analysis never lands without you.

| ID | What the report will conclude on |
| --- | --- |
| J1 | Whether the reference readings drift over time: the OLS slope in V/day with its 95% bootstrap interval, and whether that interval excludes zero. |
| J2 | Whether the drift over 365 days passes the 0.5 V recalibration limit, and how close to it the estimate and its interval are. |
| J3 | Whether a straight line extended from 240 days of readings to 365 days is a sound enough basis for the recalibration decision. |

## Questions, and the defaults taken

The plan below assumes each default. Reply on this pull request to change one.

1. Which percentile definition should the 2.5th and 97.5th percentiles use? Options: Linear interpolation between order statistics (as numpy's default); Nearest rank (no interpolation). **Default taken: Linear interpolation between order statistics (as numpy's default).**
2. Should 'passes 0.5 V' be judged on the fitted slope or on the interval? Options: The size of the fitted slope times 365, in either direction; the interval times 365 is shown in the table; Passes only if the whole interval times 365 is beyond 0.5 V; Passes if any part of the interval times 365 is beyond 0.5 V. **Default taken: The size of the fitted slope times 365, in either direction; the interval times 365 is shown in the table.**
3. Which fixed seed should the bootstrap use? Options: 1729; 0; another integer you name. **Default taken: 1729.**

## Assumptions

- The pairs resampled are whole (day, reading) rows, n drawn with replacement per resample, n = number of readings.
- A resample whose days are all equal has no slope; it is drawn again from the same generator rather than counted or raised. With 240 readings this effectively never happens.
- Drift is taken as linear in the day number from the file; 'over 365 days' is slope times 365, an extrapolation past the 240 days of data.
- Slopes are printed with 7 significant digits (`:.6e`) and volts with 6 decimals (`:.6f`), matching the summary's style.
- The seed and resample count live as constants in trend.py and are printed from those constants; STATLAB_SEED is never read by the analysis.
- All unit rows use fixed seeds inside the checks, so they give the same result on every gate run; only A2 follows STATLAB_SEED, through Hypothesis.

## Interfaces

## `src/statlab/trend.py` (new; standard library only; does not read `STATLAB_SEED` or the global `random` state)

```python
RESAMPLES: int = 2000
SEED: int = 1729

@dataclass(frozen=True)
class Line:
    slope: float       # volts per day
    intercept: float   # volts at day 0

@dataclass(frozen=True)
class SlopeInterval:
    lower: float       # 2.5th percentile of the bootstrap slopes
    upper: float       # 97.5th percentile
    resamples: int
    seed: int

def fit_line(pairs: Sequence[tuple[float, float]]) -> Line
def percentile(values: Sequence[float], q: float) -> float
def bootstrap_slopes(pairs: Sequence[tuple[float, float]], resamples: int = RESAMPLES, seed: int = SEED) -> list[float]
def bootstrap_slope_interval(pairs: Sequence[tuple[float, float]], resamples: int = RESAMPLES, seed: int = SEED) -> SlopeInterval
```

- `pairs` are `(day, reading)` as returned by `statlab.series.read_readings()`.
- `fit_line`: OLS in centred form with `math.fsum`: `slope = Σ(x-x̄)(y-ȳ) / Σ(x-x̄)²`, `intercept = ȳ - slope·x̄`. Raises `ValueError` if there are fewer than 2 pairs, if any day or reading is not finite, or if all days are equal.
- `percentile`: `q` in percent, 0 to 100. Linear interpolation between order statistics: with `s = sorted(values)`, `h = (len(s)-1)·q/100`, result `s[⌊h⌋] + (h-⌊h⌋)·(s[⌊h⌋+1] - s[⌊h⌋])` (and `s[-1]` at q=100). Raises `ValueError` for empty `values`, a non-finite value, or `q` outside [0, 100].
- `bootstrap_slopes`: validates `pairs` as `fit_line` does; `ValueError` if `resamples < 1`. Uses its own `rng = random.Random(seed)`. Each resample is `[pairs[rng.randrange(n)] for _ in range(n)]`, n = `len(pairs)`; a resample whose days are all equal is thrown away and drawn again from the same `rng`. Returns exactly `resamples` slopes in the order drawn. Same arguments give the identical list.
- `bootstrap_slope_interval`: `SlopeInterval(percentile(slopes, 2.5), percentile(slopes, 97.5), resamples, seed)` where `slopes = bootstrap_slopes(pairs, resamples, seed)`. Same errors.

## `src/statlab/report.py` (changed)

```python
YEAR_DAYS: int = 365
LIMIT_VOLTS: float = 0.5
def drift() -> str      # the text of reports/drift.md, built like summary()
def main() -> None      # writes OUTPUT/"summary.md" (unchanged) and OUTPUT/"drift.md"
```

`OUTPUT` is read from the module at call time, so a check may point it at a temporary directory. `drift()` uses `read_readings()`, `fit_line` and `bootstrap_slope_interval` with the defaults (`RESAMPLES`, `SEED`). The text, UTF-8, ends with a newline:

- first line `# Calibration readings: drift`;
- a line `N readings, from day A to day B.` as in the summary;
- a table `| Quantity | Value |` with rows `Slope (V/day)`, `Drift over 365 days (V)`, `95% interval for the slope, lower (V/day)`, `95% interval for the slope, upper (V/day)`, `95% interval for the drift over 365 days, lower (V)`, `... upper (V)`; slopes formatted `:.6e`, volts `:.6f`; 365-day values are the slope values times `YEAR_DAYS`;
- one sentence naming the method: `Bootstrap: 2000 resamples of the (day, reading) pairs, seed 1729, 2.5th and 97.5th percentiles.` (numbers taken from the constants);
- exactly one of `The 95% interval for the slope excludes zero.` (when `lower > 0 or upper < 0`) or `The 95% interval for the slope includes zero.`;
- exactly one of `The drift over 365 days passes 0.5 V.` (when `abs(slope * YEAR_DAYS) > LIMIT_VOLTS`) or `The drift over 365 days does not pass 0.5 V.`.

No date, time, host name or path appears in the text.

## Blast radius

- Deleted or rewritten: nothing
- New dependencies: nothing
- Existing tests that will change: nothing

No protected file needs changing. reports/summary.md must stay the same, byte for byte. `.factory/repo.yaml` lists only describe.py under the `props` check's `covers` and routes `src/**` and `tests/properties/**` to owner review, so both components will wait for the owner's approval rather than merge automatically; widening that would need a change to the protected `.factory/repo.yaml`, which this plan does not ask for. `statlab/__init__.py` and README.md are left alone. The report build takes about a quarter of a second for the bootstrap.

## Components

| Name | What it is | Paths | Rows | Depends on |
| --- | --- | --- | --- | --- |
| trend | OLS line fit, linear-interpolation percentile and seeded pair bootstrap of the slope, standard library only. | `src/statlab/trend.py` | A1, A2, A3, A4, A5, A6, A7 | nothing |
| drift-report | Add drift() to report.py and make `python -m statlab.report` write reports/drift.md beside the unchanged reports/summary.md; commit the copy the command writes. | `src/statlab/report.py`, `reports/**` | A8 | trend |
