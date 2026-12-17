# Calibration readings: drift

240 readings, from day 1 to day 240.

| Quantity | Value |
| --- | --- |
| Slope (V/day) | 3.038880e-03 |
| Drift over 365 days (V) | 1.109194 |
| 95% interval for the slope, lower (V/day) | 2.951018e-03 |
| 95% interval for the slope, upper (V/day) | 3.124919e-03 |
| 95% interval for the drift over 365 days, lower (V) | 1.077122 |
| 95% interval for the drift over 365 days, upper (V) | 1.140596 |

Bootstrap: 2000 resamples of the (day, reading) pairs, seed 1729, 2.5th and 97.5th percentiles.

The 95% interval for the slope excludes zero.

The drift over 365 days passes 0.5 V.

## J1: do the readings drift?

The least-squares slope is 3.038889e-03 V/day, with a 95% bootstrap interval from 2.951018e-03 to 3.124919e-03 V/day (2000 resamples of whole (day, reading) rows, seed 1729, percentile method). Zero lies outside that interval, as stated above. The slope is positive.

## J2: against the 0.5 V limit

Slope times 365 days is 1.109194 V, against a limit of 0.5 V: 2.22 times the limit. The interval for the drift runs from 1.077122 V to 1.140596 V; its lower end is 0.577122 V from the limit and is 2.15 times it. The decision rule used is the size of the fitted slope times 365.

## J3: is a straight line from the first 240 readings a sound basis for 365 days?

The 365-day figure extends the line 125 days beyond the last reading (day 240); nothing in the data tests that stretch. Within the data, the line looks adequate: residual standard deviation 0.047509 V, lag-1 autocorrelation of the residuals -0.002, and slopes of 3.021051e-03 V/day over the first 120 readings and 3.172692e-03 V/day over the rest. The drift would have to fall to under 1.369863e-03 V/day on average to stay inside the limit, about 0.45 of the fitted slope. The margin is large enough that the decision does not hinge on small departures from a line, but the data cannot show that the drift continues, that it is linear beyond day 240, or that the interval is as narrow as stated if neighbouring days are not independent (the pair bootstrap assumes they are; the low residual autocorrelation is only mild support). The readings are synthetic stand-ins, so none of this describes a real bench.
