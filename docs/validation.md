# Validating the models

Run `python -m unittest discover -s tests -v` from the repository root after [installing the dependencies](../readme.md#run-locally). The tests use synthetic data. A passing test checks an implementation against an assumption, not the predictive value of the assumption.

## Two independent checks

**Reverse LBO.** The [worked API request](api.md#local-curl-examples) starts with 100 million of EBITDA. At 4.5× leverage, entry debt is 450 million. Exit EBITDA of 120 million at 10× gives 1,200 million of enterprise value. After paying down 250 million, the sponsor receives 1,000 million at exit. Check the bid by solving *forward* for the realized IRR from the equity invested. Use the unrounded API value, not the display value.

**European options.** With no dividends, buying a call and selling a put replicates a forward. At spot and strike of 100, one year, a 5% continuously compounded rate and 20% volatility, the call is 10.450584 and the put is 5.573526. Their difference must equal spot less the discounted strike. The reference prices below are rounded to six decimals; the parity check uses full precision.

```python
from math import exp, isclose
from app.pricing import black_scholes

bid = 851877572.016461
irr = (1_000_000_000 / (bid - 450_000_000)) ** (1 / 5) - 1
assert isclose(irr, 0.20, abs_tol=1e-12, rel_tol=0)
prices, _ = black_scholes(100, 100, 1, .05, .2)
call, put = prices['call'], prices['put']
assert round(call, 6) == 10.450584 and round(put, 6) == 5.573526
assert abs(call - put - (100 - 100 * exp(-.05))) < 1e-12
```

The parity check applies to the analytic model. Monte Carlo prices have sampling error; a fixed seed makes draws repeatable, not exact. Workbook tests inspect formulas and cached values without recalculating in Excel. See [model limitations](models.md) for the assumptions behind the numbers.

## Local pricing benchmarks

Measured on Apple M3, arm64, Python 3.12.13, NumPy 2.3.5 and SciPy 1.16.3 at `ff8d527`. Each figure is the median time per call across nine batches after one warm-up. Simulations generate 5,000 terminal values over 20 steps and retain 40 paths. Inputs are synthetic.

| Calculation | Calls per batch | Median per call |
| --- | ---: | ---: |
| Delta and gamma, 10 strikes × 10 expiries | 100 | 0.049 ms |
| Geometric Brownian motion | 1 | 1.80 ms |
| Heston stochastic volatility | 1 | 2.95 ms |

These measure the Python functions including random draws and path conversion. They exclude imports, HTTP, provider latency, JSON encoding and serverless cold starts. They are neither production response times nor a comparison to a previous implementation.

```python
import statistics, timeit
import numpy as np
from app.pricing import generate_greeks_heatmap, simulate

for expr, n in [
    ('generate_greeks_heatmap(100,.05,.2)', 100),
    ('simulate(100,20/252,.05,.2,20)', 1),
    ('simulate(100,20/252,.05,.2,20,heston=(2,.3,-.7))', 1),
]:
    np.random.seed(42)
    timer = timeit.Timer(expr, globals=globals())
    timer.timeit(1)
    print(expr, statistics.median(timer.repeat(9, n)) * 1000 / n, 'ms')
```
