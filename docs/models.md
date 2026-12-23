# Workbench models

These are scenario and historical-analysis tools, not forecasts. Monetary figures are in the stated currency or quote denomination; per-share values are distinct from company totals. Rates called percentages use percentage points unless noted; multiples are ratios, not percentages. Market snapshots, reporting periods, and FX dates need not coincide.

## 1. Discounted cash flow

Let $g$ be annual forecast growth, $w$ WACC, and $g_T$ perpetual growth (all decimals). Let $m$ be the exit EBITDA multiple, $D_{\mathrm{net}}$ net debt, and $N$ shares outstanding. Forecast five year-end flows and choose one terminal method:

$$
\begin{aligned}
\mathrm{FCF}_t &= \mathrm{FCF}_0(1+g)^t, \qquad t=1,\ldots,5 \\
\mathrm{TV}_5 &=
\begin{cases}
\mathrm{FCF}_5(1+g_T)/(w-g_T) & \text{perpetual growth} \\
m\,\mathrm{EBITDA}_0(1+g)^5 & \text{exit multiple}
\end{cases} \\
\mathrm{EV} &= \sum_{t=1}^5 \frac{\mathrm{FCF}_t}{(1+w)^t}
              + \frac{\mathrm{TV}_5}{(1+w)^5} \\
P_{\mathrm{fair}} &= \frac{\mathrm{EV}-D_{\mathrm{net}}}{N}
\end{aligned}
$$

Use absolute monetary amounts and an unscaled share count. Upside is the percentage difference from a positive current price. The sensitivity grid varies WACC by 0.5 percentage points per step and terminal growth by 0.25 points (or the multiple by 1×); invalid cells are blank. Perpetual growth must be below WACC. A single growth path and terminal assumptions can dominate the result.

The market prefill uses the latest available cash-flow column, taking reported FCF or operating cash flow plus provider-signed capex. It converts reported FCF, net debt and EBITDA to the quote denomination when needed. This combines a statement-period flow with snapshot fundamentals and price; prefilled FCF is not independently reconciled to unlevered FCF. References: `app/models.py::dcf`, `app/market.py::valuation` and `fx_rate`, `app/workbooks.py::dcf_workbook` (forecast rows 19–23, outputs B12:B16).

## 2. Comparable companies

Market cap is quote price times shares; net debt is debt less cash; EV is market cap plus net debt. The unweighted median of usable peer EV/EBITDA multiples times target EBITDA gives implied EV. Subtract target net debt for implied equity; implied price is available only with a target share count. Peers without usable fundamentals or FX, nonpositive EBITDA, or a multiple strictly outside the usable interval `0 < EV/EBITDA < 150` (including the endpoints) do not enter the median. Peer selection, differing accounting periods, and business mix can outweigh the apparent precision of the multiple.

Price and market cap are converted from the quote denomination; net debt and EBITDA from the reporting currency. The comparison uses the requested denomination, otherwise the public target's quote denomination or, for a private target, the first fetched peer's denomination available for normalization. FX uses the latest available close from a five-day lookup, or just denomination arithmetic for same-currency subunits (`GBp`, `ZAc`, `ILA`). Manual target amounts are already in the comparison denomination: crore for INR, millions otherwise; the model and workbook use absolute units. Private targets require EBITDA and default net debt to zero if omitted. The databook reads one numeric EBITDA, debt and cash value each from the first sheet's columns A/B, applies the supplied scale and computes net debt; it does not evaluate spreadsheet formulas. References: `app/market.py::cached_comparable`, `comps` and `fx_rate`; `app/workbooks.py::databook` and `write_comps_sheet`.

## 3. Reverse LBO

Solve for the entry EV consistent with the target sponsor IRR, not for IRR at a given price. Let $B_0$ and $B_T$ be entry and exit EBITDA, $L$ entry leverage, $m$ the exit EBITDA multiple, and $Q$ total debt paydown. Use years for the hold $T$ and convert the input IRR to decimal $r$.

$$
\begin{aligned}
D_0 &= B_0 L, \qquad D_T = \max(0,D_0-Q), \qquad \mathrm{EV}_T = B_T m \\
E_0 &= \frac{\mathrm{EV}_T-D_T}{(1+r)^T} \\
\mathrm{EV}_0 &= D_0+E_0, \qquad m_0 = \frac{\mathrm{EV}_0}{B_0}
\end{aligned}
$$

EBITDA, debt, equity and EV share one monetary denomination. Comps mode holds EBITDA flat and estimates paydown from entry EBITDA times the decimal FCF conversion times hold years. A zero exit multiple selects the peer median. Defaults are 20% IRR, five years, 4.5× leverage and 50% conversion. Explicit and illustrative modes instead take exit EBITDA, total paydown and a positive exit multiple directly. No interim distributions, financing fees, or detailed debt and cash schedules are modeled; excess paydown does not accumulate as cash. The 5×5 entry-EV grid steps entry leverage by 0.5× and exit multiple by 1× for comps or 0.5× otherwise. Cells with negative leverage, nonpositive exit multiple, or exit EV below exit debt are blank.

**Worked illustrative case:** use 100 million of entry EBITDA, 120 million of exit EBITDA, 250 million of paydown and a 10× exit multiple, with 4.5× entry leverage, five years and a 20% IRR. Entry debt is 450 million; exit debt is 200 million; exit EV is 1,200 million and exit equity is 1,000 million. Sponsor equity today is 401.88 million, so entry EV is 851.88 million, or 8.52× entry EBITDA. The calculation uses absolute amounts; millions are used here only for readability. References: `app/models.py::lbo` (including `scenario`), `app/workbooks.py::lbo_workbook` (B11:B16 and sensitivity grid).

## 4. Portfolio risk

Treat the entered position value as exposure to one ticker. Use daily simple close-to-close returns over the available history (at least 20 returns). Let $\mu$ and $\sigma$ be the daily sample mean and standard deviation (decimal returns), $c$ the confidence fraction, and $h$ the horizon in trading days. The normal loss fractions before flooring are:

$$
\begin{aligned}
\alpha &= 1-c, \qquad z = \Phi^{-1}(\alpha) \\
\mathrm{VaR}_{\mathrm{normal}} &= -\mu h-\sigma\sqrt{h}\,z \\
\mathrm{ES}_{\mathrm{normal}} &= -\mu h+\sigma\sqrt{h}\,\frac{\phi(z)}{\alpha}
\end{aligned}
$$

Here $\Phi$ and $\phi$ are the standard normal CDF and density. Historical VaR and expected shortfall (ES) negate the daily empirical $\alpha$-quantile and the mean of returns at or below it, respectively, then scale by $\sqrt h$. All four loss estimates are floored at zero and multiplied by the position value. Square-root scaling is an approximation, not a multi-day historical backtest.

Stress windows use **first-to-trough loss**, not peak-to-trough drawdown or a full-window return:

$$
\mathrm{Loss\ fraction} = 1-\frac{\min(\text{available closes})}{\text{first available close}}
$$

Fewer than two closes gives no result; a partially covered window can still produce one. Stress is shown as currency loss and percentage. The separate GBM simulation uses **zero expected simple-return drift**, not the historical mean, with annualized volatility $\sigma\sqrt{252}$ and time $h/252$ years. The log increment retains the variance correction in the GBM formula below. The tool samples 5,000 terminal values and plots 40 trajectories; the histogram is not the source of the four VaR/ES numbers. References: `app/market.py::risk` and `ticker_history`, `app/pricing.py::simulate`.

## 5. Option pricing and simulation

Estimate annualized volatility from the sample standard deviation of daily log returns times `√252`, using the chosen lookback anchored to the last available close. Skew and excess kurtosis summarize those log returns. Time to expiry is calendar days divided by 365; the simulation uses at least five steps, otherwise `floor(252 × years)`. Strike defaults to spot and the annual rate defaults to Yahoo's `^TNX` close read as a percentage. That Treasury yield is a proxy, not a currency- or maturity-matched curve. Prices are per underlying unit in its quote denomination.

For the European, no-dividend Black–Scholes reference, let $S$ be spot, $K$ strike, $T$ years to expiry, $r$ the annual rate and $\sigma$ annualized volatility (both decimals).

$$
\begin{aligned}
d_1 &= \frac{\ln(S/K)+(r+\sigma^2/2)T}{\sigma\sqrt T},
\qquad d_2 = d_1-\sigma\sqrt T \\
C &= S\Phi(d_1)-Ke^{-rT}\Phi(d_2) \\
P &= Ke^{-rT}\Phi(-d_2)-S\Phi(-d_1)
\end{aligned}
$$

Delta is price change per unit of spot, gamma is delta change per unit of spot, vega is per volatility percentage point and theta is per calendar day. The call-delta and gamma grids vary strike and calendar expiry with spot, rate and volatility fixed. These are Black–Scholes Greeks even when Heston is selected.

GBM uses exponential steps; displayed GBM call and put use the analytic reference. Heston starts variance at the historical annual variance and uses the same value as long-run variance. Its Euler update uses $v^+=\max(v,0)$; $\kappa$, $\xi$ and $\rho$ control mean reversion, vol-of-vol and correlation between standard normal shocks $Z_v$ and $Z_S$. For a step of $\Delta t$ years:

$$
\begin{aligned}
\Delta\ln S_{\mathrm{GBM}} &= (r-\sigma^2/2)\Delta t+\sigma\sqrt{\Delta t}\,Z_S \\
\Delta v_{\mathrm{Heston}} &= \kappa(\sigma^2-v^+)\Delta t+\xi\sqrt{v^+\Delta t}\,Z_v \\
\Delta S_{\mathrm{Heston}} &= S\left(r\Delta t+\sqrt{v^+\Delta t}\,Z_S\right)
\end{aligned}
$$

Heston uses an arithmetic price update, not a log step or a calibrated model; it can produce negative prices. Nonfinite or negative terminal values are rejected, but intermediate prices are not separately checked.

Heston call and put are discounted sample means of their terminal payoffs; a separate simulated call is reported for either model. The call ITM percentage counts terminal prices strictly above strike and is a model-based frequency, not a forecast. Simulations use 5,000 draws and plot only 40 paths; estimates vary across runs and Heston also has discretization error. References: `app/market.py::options`, `app/pricing.py::price_and_volatility`, `black_scholes`, `generate_greeks_heatmap` and `simulate`.

### Implied volatility surface

Take the provider's IV for calls in the first eight listed expiries, skipping expired entries and keeping finite strikes and finite IVs above 0.1% with positive volume. Axes are strike in the quote denomination, UTC-based calendar days to expiry, and IV in percent. Linearly interpolate scattered points onto 30 strike by 15 expiry coordinates; outside the observed convex hull there is no interpolated value. The latest included last-trade date, when available, does not make the surface a synchronized snapshot. This is a call-only interpolation, not IV inversion, smoothing, or an arbitrage-free calibration. Reference: `app/market.py::surface`.

## 6. Portfolio optimizer

Use up to five years of daily closes aligned on common dates (at least 30 price rows), then compute daily simple returns. Symbols are treated as Indian listings (`.NS` by default, `.BO` also supported); allocations are INR. Both portfolios are long-only, fully invested and weight-capped. A view replaces the asset's estimated daily mean with the entered annual percentage divided by 252 by shifting its return series; observed covariance and historical performance are unchanged.

Mean-variance optimization (MVO) targets the maximum excess-return-to-risk ratio, using a geometrically converted daily risk-free rate. If the cap only allows equal weighting, MVO uses equal weights directly. If even the highest-return capped allocation cannot beat the daily risk-free rate, MVO minimizes risk instead. A failed fit is reported, not silently replaced. Hierarchical risk parity (HRP) fits observed returns only, limiting clustering to two clusters for fewer than four assets. Both outputs are normalized and checked against the cap; money is rounded to cents by largest remainder to preserve the entered total.

Expected return is the estimated daily mean times 252; volatility is observed daily standard deviation times `√252`. Both are shown in percent; Sharpe is dimensionless. VaR and CVaR are one-day historical loss percentages. The performance chart compounds same-sample observed returns at fixed weights, without trading costs or an out-of-sample test. The return/volatility cloud uses 1,200 random Dirichlet allocations contracted toward equal weights to satisfy the cap; it is not a computed efficient frontier. References: `app/market.py::adjusted_prices`, `allocate` and `optimizer`.

## 7. Pairs analysis

Align the two daily closing-price series by shared dates (at least ten). Keep each price in its own provider quote denomination; there is no FX conversion. Rebase each series to 100 at the first shared close for visual comparison. Fit `ln(price₁) = α + β ln(price₂) + residual` by OLS; the residual is the log spread and its z-score uses the full-sample mean and sample standard deviation. The cointegration test uses the same ordered log prices, flags `p < 0.05`, and is not a test on rebased returns. The ±2 z-score lines are visual guides, not validated trade triggers. Fit and z-scores are in-sample, beta is a log-price slope rather than a share hedge ratio, and reversing the tickers can change the fit and test. Reference: `app/market.py::pairs` and `daily_close`.

## 8. Credit screening

Use the latest common balance-sheet and income-statement date, with snapshot debt or EBITDA if that statement field is missing. Market equity is latest close times shares, converted from the quote denomination to the reporting currency when possible. Altman Z is `1.2A + 1.4B + 3.3C + 0.6D + E`, with working capital/assets, retained earnings/assets, EBIT/assets, market equity/liabilities and sales/assets, respectively. Zones are Safe above 2.99, Grey above 1.81 through 2.99, and Distress otherwise. Missing inputs or invalid denominators suppress the score. This is a general screen, not a sector-adjusted rating.

The one-year default proxy uses `V = debt + market equity`, `σ_A = σ_equity × market equity / V` (annualized log-return volatility from the past year), and `DD = [ln(V/debt) + 0.04 − σ_A²/2] / σ_A`. It reports `100 × Φ(−DD)` as a percentage, with zero for reported zero debt and no estimate if positive-debt inputs are unavailable. This is a simplified structural proxy, not a calibrated default probability: it uses gross debt as the barrier, a fixed 4% rate and no fitted asset value or debt maturity structure. Leverage is debt/EBITDA; coverage is EBITDA/absolute interest expense. Headroom is `4 × EBITDA − debt`; the 3×/4×/5× EBITDA ladder gives illustrative gross debt levels, not commitments or covenants. Amounts use the reporting currency and ratios are multiples. References: `app/market.py::credit` and `fx_rate`, `app/pricing.py::price_and_volatility`.
