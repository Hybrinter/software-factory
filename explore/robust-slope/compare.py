"""Compare the OLS slope with the Theil-Sen slope on the reference readings.

Run from the repository root:  PYTHONPATH=src python3 -I explore/robust-slope/compare.py
(-I ignores PYTHONPATH, so the script inserts src/ itself.) Standard library only.
All randomness uses fixed seeds in this file; STATLAB_SEED is not read.
"""

from __future__ import annotations

import math
import random
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from statlab.series import read_readings  # noqa: E402
from statlab.trend import bootstrap_slope_interval, fit_line, percentile  # noqa: E402

YEAR, LIMIT = 365, 0.5
THRESH = LIMIT / YEAR  # slope below which the 365-day drift would not pass 0.5 V


def theil_sen(pairs):
    s = [
        (pairs[j][1] - pairs[i][1]) / (pairs[j][0] - pairs[i][0])
        for i in range(len(pairs))
        for j in range(i + 1, len(pairs))
        if pairs[j][0] != pairs[i][0]
    ]
    return statistics.median(s), s


def sen_ci(pairs, slopes, z=1.959964):
    """Sen (1968) distribution-free 95% interval from the ordered pairwise slopes (no ties)."""
    n, N = len(pairs), len(slopes)
    var_s = n * (n - 1) * (2 * n + 5) / 18
    c = z * math.sqrt(var_s)
    m1 = int(math.floor((N - c) / 2))  # 1-based ranks
    m2 = int(math.ceil((N + c) / 2)) + 1
    s = sorted(slopes)
    return s[m1 - 1], s[m2 - 1]


def ols_se(pairs, line):
    n = len(pairs)
    mx = sum(x for x, _ in pairs) / n
    sxx = sum((x - mx) ** 2 for x, _ in pairs)
    rss = sum((y - line.intercept - line.slope * x) ** 2 for x, y in pairs)
    return math.sqrt(rss / (n - 2) / sxx)


def ts_bootstrap(pairs, resamples, seed):
    rng = random.Random(seed)
    n = len(pairs)
    out = []
    while len(out) < resamples:
        r = [pairs[rng.randrange(n)] for _ in range(n)]
        if len({x for x, _ in r}) < 2:
            continue
        out.append(theil_sen(r)[0])
    return percentile(out, 2.5), percentile(out, 97.5)


def main():
    pairs = read_readings()
    n = len(pairs)
    ols = fit_line(pairs)
    se = ols_se(pairs, ols)
    boot = bootstrap_slope_interval(pairs)
    ts, slopes = theil_sen(pairs)
    lo, hi = sen_ci(pairs, slopes)
    print(f"n = {n}, pairwise slopes = {len(slopes)}")
    print(f"OLS slope         {ols.slope:.6e} V/day  (365 d: {ols.slope*YEAR:.6f} V)")
    print(f"  textbook SE     {se:.6e};  pair-bootstrap 95% [{boot.lower:.6e}, {boot.upper:.6e}]")
    print(f"Theil-Sen slope   {ts:.6e} V/day  (365 d: {ts*YEAR:.6f} V)")
    print(f"  Sen 95% CI      [{lo:.6e}, {hi:.6e}]")
    tb = ts_bootstrap(pairs, 400, 1729)
    print(f"  pair-bootstrap 95% (400 resamples, seed 1729) [{tb[0]:.6e}, {tb[1]:.6e}]")
    d = ts - ols.slope
    print(f"difference TS-OLS {d:.6e} V/day = {100*d/ols.slope:+.2f}% of OLS = {d/se:+.2f} OLS SEs"
          f" = {d*YEAR*1000:+.2f} mV over 365 d")
    print(f"decision threshold slope {THRESH:.6e}; OLS/threshold {ols.slope/THRESH:.3f},"
          f" TS/threshold {ts/THRESH:.3f}")

    # Are there bad days? Robust z of OLS and TS residuals (MAD scale).
    for name, b, a in [("OLS", ols.slope, ols.intercept),
                       ("TS", ts, statistics.median(y - ts * x for x, y in pairs))]:
        res = [y - a - b * x for x, y in pairs]
        med = statistics.median(res)
        mad = 1.4826 * statistics.median(abs(r - med) for r in res)
        big = [(int(x), round((r - med) / mad, 2)) for (x, _), r in zip(pairs, res)
               if abs(r - med) / mad > 3]
        sd = statistics.stdev(res)
        print(f"{name} residuals: sd {sd:.6f}, MAD-sd {mad:.6f}, |robust z|>3: {big}")

    # Adversarial: k bad days at the end, each d volts low. Smallest d (0.01 V steps)
    # that brings the 365-day drift under 0.5 V for each estimator.
    print("\nbad days at days 241-k..240, each reading lowered by d; smallest d that flips the"
          " decision (search to 20 V):")
    for k in (1, 2, 5, 10, 20, 40):
        res = {}
        for name, est in (("OLS", lambda p: fit_line(p).slope), ("TS", lambda p: theil_sen(p)[0])):
            # bisection on d: slope decreases monotonically in d for both estimators
            def bad(dd):
                return [(x, y - dd) if x > n - k else (x, y) for x, y in pairs]
            if est(bad(20.0)) >= THRESH:
                res[name] = ">20"
                continue
            a, b = 0.0, 20.0
            while b - a > 1e-3:
                m = (a + b) / 2
                a, b = (m, b) if est(bad(m)) >= THRESH else (a, m)
            res[name] = f"{b:.3f}"
        print(f"  k={k:2d}: OLS needs d >= {res['OLS']} V, Theil-Sen needs d >= {res['TS']} V")

    # Random bad days: k random days get +/- 0.5 V (about 10 residual sds). 200 trials each.
    print("\nrandom bad days: k days at random get a reading error of +/-0.5 V (sign random);"
          " 200 trials, seed 81")
    rng = random.Random(81)
    for k in (1, 3, 5, 10):
        do, dt = [], []
        for _ in range(200):
            idx = set(rng.sample(range(n), k))
            p = [(x, y + rng.choice((-0.5, 0.5))) if i in idx else (x, y)
                 for i, (x, y) in enumerate(pairs)]
            do.append(abs(fit_line(p).slope - ols.slope))
            dt.append(abs(theil_sen(p)[0] - ts))
        print(f"  k={k:2d}: median |shift| OLS {statistics.median(do):.2e}, TS"
              f" {statistics.median(dt):.2e}; max OLS {max(do):.2e}, TS {max(dt):.2e} V/day")


if __name__ == "__main__":
    main()
