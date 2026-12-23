# Financial workbench API reference

All 15 operations are `POST /api/workbench/<operation>` with `Authorization: Bearer <WORKBENCH_TOKEN>`. The Flask app will not start without a nonblank `WORKBENCH_TOKEN`. Use `Content-Type: application/json` and a JSON object, including `{}` for `sample-lbo`; only `databook` uses multipart form data. JSON requests are limited to 256 KiB; multipart requests to 5 MiB and four form parts.

JSON success (`200`): `{ "data": ..., "source": ..., "asOf": ..., "currency": ... }`. `source` is `market`, `manual`, `mixed`, or `illustrative`; `asOf` is an observation/reporting date (`YYYY-MM-DD`) or `null`, and `currency` may be `null`. Charts use Plotly `{ "data": [...], "layout": {...} }`. Unavailable and non-finite result values are serialized as `null`. Workbook downloads return `200` with `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` and an attachment filename, not a JSON envelope. Responses use `Cache-Control: no-store`.

Errors use `{ "error": "message", "fields": { "field": "message" } }`; `fields` may be empty. Statuses: `400` malformed JSON/form data; `401` missing or invalid token; `404` unknown path; `405` wrong method; `413` request or expanded workbook too large; `415` wrong media type; `422` invalid fields, unavailable model inputs, or infeasible calculation; `429` provider rate limit; `502` unavailable or unusable market data/provider failure; `504` provider timeout; `500` unexpected calculation failure.

Fields below are required unless described as optional, defaulted, or conditional. Unknown fields are rejected. Text is trimmed; control characters are rejected. Numeric fields accept finite numbers or numeric strings (not booleans), with magnitude at most `1e18`; `null` or `""` uses the default where one exists. Ranges are inclusive unless stated otherwise. Tickers are uppercased, 1–25 characters, start with `A–Z`, `0–9`, or `^`, and may also contain `.`, `=`, or `-` after the first character. Ticker lists accept an array or comma-separated string and reject duplicates. Currency fields accept uppercase three-letter codes, `GBp`, `ZAc`, `ILA`, or aliases `$`/`₹`/`€`/`£` for USD/INR/EUR/GBP. Amounts are in absolute currency units unless stated otherwise. A percent input takes `20` for 20%; a fraction takes `0.20`. Multiples are plain numbers, without an `x` suffix.

## Search and comparables

- **`search`** — `q`: nonempty query, up to 80 characters. Returns equity matches (`symbol`, `name`, `exch`) from a Yahoo search requesting 10 quotes; no currency or observation date.
- **`comps`** — `mode` defaults to `public`; use `private` for a non-listed target. `target` is a ticker in public mode or an optional label (up to 60 characters, default `Private target`) in private mode. `peers`: 1–15 distinct tickers, excluding the target. `manual_ebitda` (at least `1e-9`) is required in private mode and optional in public mode. `manual_net_debt` is signed and optional (default zero in private mode; otherwise market data). Both overrides are in crore for INR and millions otherwise. Optional `currency` sets the comparison currency; by default it is the public target's quote currency or, for a private target, the first peer quote currency found. `lbo_irr`, `lbo_years`, `lbo_leverage`, `lbo_fcf`, and `lbo_exit_mult` use the LBO defaults and bounds below. Target EBITDA must be positive and net debt must be available. Peers missing usable fundamentals or FX, or with EV/EBITDA outside `(0, 150)`, are excluded; at least one usable peer is required. Returns normalized absolute amounts, peer median, excluded tickers, FX/override provenance, implied valuation and reverse LBO analysis. Pass `data.export_inputs` directly to `lbo.xlsx` to include the comparables sheet.
- **`valuation`** — `ticker`; optional `fetch` is accepted but ignored. Returns current price per share, absolute share count, FCF, net debt, EBITDA, beta and provenance. Reported monetary amounts are converted into the quote currency when needed; `asOf` is the latest cash-flow statement date. Net debt and EBITDA can be `null`. Use the relevant fields as inputs to `dcf`, not the entire response object.

## Reverse LBO

**`lbo`**, **`lbo.xlsx`** — same JSON input. `lbo` returns the scenario values, assumptions and sensitivity grid; `lbo.xlsx` downloads `lbo.xlsx`.

| Field | Input |
| --- | --- |
| `mode` | `comps`, `explicit`, or `illustrative`. |
| `currency` | Defaults to `USD`; labels the scenario, without FX conversion. |
| `target_ebitda` | Entry EBITDA, absolute, at least `1e-9`. |
| `lbo_irr` | Target IRR, percent, 0–1000; default 20. |
| `lbo_years` | Holding period in years (fractional allowed), 0.01–50; default 5. |
| `lbo_leverage` | Entry debt/EBITDA multiple, 0–100; default 4.5. |
| `lbo_fcf` | FCF conversion, percent, 0–100; default 50; comps mode only. |
| `lbo_exit_mult` | Exit EV/EBITDA multiple, 0–150; default 0. In comps mode, 0 selects `peer_median`; the effective multiple must be positive. |
| `peer_median` | Peer EV/EBITDA multiple, 0–150; default 0. |
| `exit_ebitda`, `debt_paydown` | Required in explicit/illustrative mode and forbidden in comps mode. Absolute amounts; exit EBITDA at least `1e-9`, paydown nonnegative. |
| `target`, `peers` | Optional together in comps mode only; see below. |

Exit debt cannot exceed exit enterprise value. `illustrative` uses the same input rules as `explicit` and returns `source: "illustrative"` instead of `"manual"`.

Optional comparable detail is validated by both endpoints. Supply one `target` object and a `peers` array of 1–15 objects. Each needs a distinct case-insensitive `ticker` label (up to 60 characters), signed `net_debt`, and `ebitda` of at least `1e-9`. Peers require nonnegative `price` (per share) and `market_cap`; the target may omit either or set it to `null`. Optional `currency` must match the scenario. `ev`, `shares`, `financial_currency`, `multiple`, and `fx` are accepted but not used as inputs to the workbook calculation. Peer multiples must be strictly between 0 and 150; target EBITDA and the calculated peer median must agree with the scenario (relative tolerance `1e-8`).

## Discounted cash flow

**`dcf`**, **`dcf.xlsx`** — same JSON input, fixed five-year projection. `dcf` returns enterprise/equity values, intrinsic value per share, upside in percent (or `null` without a nonzero current price), assumptions and sensitivity. `dcf.xlsx` downloads `dcf.xlsx`.

| Field | Input |
| --- | --- |
| `ticker` | Optional display label up to 60 characters; default empty. No market lookup. |
| `currency` | Defaults to `USD`; no FX conversion. |
| `fcf` | Signed absolute free cash flow. |
| `shares` | Absolute share count, at least `1e-9`. |
| `current_price` | Nonnegative price per share; default 0. |
| `net_debt` | Signed absolute net debt; default 0. |
| `method` | `growth` (default) or `multiple`. |
| `ebitda` | Absolute EBITDA; required and nonnegative for `multiple`, optional (default 0) for `growth`. |
| `growth_rate` | Percent, −99 to 1000. |
| `discount_rate` | Percent, 0.01–1000. |
| `terminal_rate` | With `growth`: percent, −99 to 1000 and strictly below `discount_rate`. With `multiple`: exit multiple, `1e-9`–1000. |

Returned assumption rates are fractions, except `terminal_rate` in multiple mode, which remains a multiple.

## Databook workbooks

- **`sample-lbo`** — JSON `{}` only. Downloads `sample-lbo.xlsx` with EBITDA 100, total debt 40, and cash 10.
- **`databook`** — multipart file field `databook` (exactly one `.xlsx` file). Optional text fields `currency` (default `USD`) and `units` (`absolute`, default; `millions`; `crore`) may each occur once. Uses columns A (label) and B (numeric cell, no formulas or numeric strings) in the first 10,000 rows of the first sheet. Include exactly one row per group (labels are case-insensitive): `EBITDA`, `Adjusted EBITDA`, `Operating EBITDA`, or `LTM EBITDA`; `Total Debt`, `Gross Debt`, or `Total Borrowings`; `Cash`, `Cash & Equivalents`, or `Cash and Cash Equivalents`. EBITDA must be at least `1e-9`; debt and cash must be nonnegative. Archives may contain at most 128 entries and 20 MiB expanded; encrypted entries and VBA projects are rejected. Returns absolute `ebitda`, `total_debt`, `cash`, and `net_debt`, plus `manual_inputs` for `comps` (crore for INR, millions otherwise). `units` scales input values but does not convert currencies.

## Portfolio, options, and credit

- **`optimizer`** — `tickers`: 2–15 distinct exchange tickers; unsuffixed tickers get `.NS` (explicit `.NS` and `.BO` are retained), and normalized names must still be distinct. `amount`: INR 0.01–`1e12`, at most two decimal places. `risk_free`: annual percent, −99 to 100, default 5. `max_weight`: percent per asset, 0.01–100, large enough to permit full allocation across the selected assets. `confidence_level`: fraction, 0.5–0.999, default 0.95. Optional `user_views`: object mapping selected tickers to annual return percentages (−99 to 1000), or a comma-separated `TICKER=percentage` string (max 450 characters, default empty); no duplicate normalized tickers. Requires at least 30 aligned daily closes and usable return variance for each asset. Returns MVO and HRP strategies; `weights` are fractions, allocation `weight` and return/volatility/VaR/CVaR metrics are percent, and allocation `money` is INR.
- **`risk`** — `ticker`, `value` (position value in quote currency, at least 0.01), `confidence` (fraction, 0.5–0.999, default 0.95), `horizon` (integer trading days, 1–252). Requires at least 20 daily returns. Returns VaR and expected shortfall in currency units, mean return and sigma as fractions, stress losses (amount and percent), and simulation charts.
- **`options`** — `ticker`; `period_unit` is `d`, `mo`, or `y` (default `y`); `period_num` is an integer starting at 1, default 1, with maxima 3650, 120, and 10 respectively. `strike` is in quote currency, at least 0.00001, default latest price. `rf_rate` is percent, −50 to 100, default latest `^TNX` yield. `days_expiry` is calendar days, 1–730, default 30. `model_choice` is `gbm` (default) or `heston`; `heston_rho` is a correlation (−1 to 1, default −0.7), `heston_kappa` is mean reversion (0–20, default 2), and `heston_xi` is volatility of volatility (0–5, default 0.3). Needs nonconstant usable price history and valid simulated prices. Returns prices in quote currency, annualized `sigma` and `prob_itm` in percent, Black–Scholes reference prices, Greeks, charts and strike/rate provenance.
- **`surface`** — `ticker` only. Returns a call implied-volatility surface in percent against strike (quote currency) and calendar days to expiry. Uses up to eight expirations, positive-volume calls and implied-volatility fractions above 0.001; requires at least three usable points and sufficient distinct strikes and expirations.
- **`pairs`** — distinct `ticker1` and `ticker2`; `period` is `1mo`, `3mo`, `6mo`, `1y` (default), `2y`, `5y`, `10y`, `max`, or `ytd`. Needs at least 10 overlapping daily prices and nonzero usable variance in both log prices and the spread. No FX conversion or response currency. Returns prices rebased to 100, log-price residual spread, z-scores and cointegration metrics (p-value as a fraction).
- **`credit`** — `ticker` only. Requires income statement and balance sheet data with a common reporting date. Returns credit metrics and debt ladder in the reporting currency (market cap converted if needed), leverage/coverage multiples, Altman Z-score, and one-year default probability in percent with a fixed 4% risk-free rate. Metrics with insufficient inputs can be `null`; provenance distinguishes statement and market dates.

## Local curl examples

Run the Flask service on port 5088 with `WORKBENCH_TOKEN` set, and set the same variable in the shell running curl. These operations do not need a market data provider.

```sh
base=http://127.0.0.1:5088/api/workbench
lbo='{"mode":"explicit","currency":"USD","target_ebitda":100000000,"exit_ebitda":120000000,"debt_paydown":250000000,"lbo_exit_mult":10}'
dcf='{"ticker":"Example","currency":"USD","fcf":25000000,"shares":10000000,"growth_rate":6,"discount_rate":10,"terminal_rate":2}'

curl --fail-with-body -sS -H "Authorization: Bearer $WORKBENCH_TOKEN" \
  -H 'Content-Type: application/json' --data "$lbo" "$base/lbo"
curl --fail-with-body -sS -H "Authorization: Bearer $WORKBENCH_TOKEN" \
  -H 'Content-Type: application/json' --data "$dcf" "$base/dcf"

curl --fail -sS -H "Authorization: Bearer $WORKBENCH_TOKEN" \
  -H 'Content-Type: application/json' --data "$lbo" "$base/lbo.xlsx" -o lbo.xlsx
curl --fail -sS -H "Authorization: Bearer $WORKBENCH_TOKEN" \
  -H 'Content-Type: application/json' --data "$dcf" "$base/dcf.xlsx" -o dcf.xlsx

curl --fail -sS -H "Authorization: Bearer $WORKBENCH_TOKEN" \
  -H 'Content-Type: application/json' --data '{}' "$base/sample-lbo" -o sample-lbo.xlsx &&
curl --fail-with-body -sS -H "Authorization: Bearer $WORKBENCH_TOKEN" \
  -F 'databook=@sample-lbo.xlsx' -F 'currency=USD' -F 'units=millions' "$base/databook"
```

The upload returns absolute EBITDA `100000000` and net debt `30000000`, with `manual_inputs.manual_ebitda` of `100` and `manual_inputs.manual_net_debt` of `30` in USD millions.
