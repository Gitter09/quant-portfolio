# Financial workbench API

[Open the workbench](https://hxrshit.dev/work/financial-workbench/) · [API examples](docs/api.md) · [Model equations](docs/models.md) · [Validation and benchmarks](docs/validation.md)

How much can a buyer pay today and still earn 20% a year? In the example below, a buyer borrows five times entry EBITDA and sells after five years at ten times exit EBITDA. The maximum bid is **$942.07 million**. At the same exit multiple, cutting leverage to 4× lowers the bid to **$882.25 million**.

[![Reverse LBO showing the maximum bid, sponsor equity and sensitivity to leverage and exit multiple](docs/assets/reverse-lbo.jpg)](https://hxrshit.dev/work/financial-workbench/#lbo)

This is the Python backend for the [financial workbench](https://hxrshit.dev/work/financial-workbench/). The portfolio interface is separate. The API accepts assumptions or fetches market observations and returns JSON or editable Excel workbooks. The manual models and tests run without a market feed.

## Explore the models

| Model | Question | Output |
| --- | --- | --- |
| [Reverse LBO](https://hxrshit.dev/work/financial-workbench/#lbo) | What bid meets a sponsor's return target? | Entry EV, equity cheque and sensitivity grid |
| [Comparables](https://hxrshit.dev/work/financial-workbench/#comps) | What would peers imply for a public or private company? | Median EV/EBITDA and an EV-to-equity bridge |
| [DCF](https://hxrshit.dev/work/financial-workbench/#dcf) | How much of the valuation depends on the terminal assumptions? | Five-year cash flows, terminal value and price per share |
| [Allocation](https://hxrshit.dev/work/financial-workbench/#optimizer) | How do return views affect a capped Indian equity portfolio? | Mean-variance and hierarchical risk parity weights |
| [Risk](https://hxrshit.dev/work/financial-workbench/#risk) | What could a position lose in the left tail? | Historical and normal VaR, expected shortfall and stress losses |
| [Options](https://hxrshit.dev/work/financial-workbench/#options) | How sensitive is a European option to spot and volatility? | Prices, Greeks, simulated paths and a call IV surface |
| [Pairs](https://hxrshit.dev/work/financial-workbench/#pairs) | Does a pair share a long-run price relationship? | Log-price regression, cointegration test and spread z-score |
| [Credit](https://hxrshit.dev/work/financial-workbench/#credit) | How much room is there for additional borrowing? | Debt capacity, coverage and default risk indicators |

<details>
<summary>Comparables on mobile</summary>

<img src="docs/assets/comparables.jpg" width="280" alt="Mobile comparables form with target type, peer tickers, currency and manual EBITDA and debt overrides">

</details>

## Run locally

Use Python 3.12. From the repository root in a POSIX shell:

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
export WORKBENCH_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
python -m flask --app index run --host 127.0.0.1 --port 5088 &
server_pid=$!
```

Once Flask is listening, run this in the same shell. Stop the server afterwards with `kill "$server_pid"`. Do not commit tokens or put them in browser code.

```sh
curl --fail-with-body -sS http://127.0.0.1:5088/api/workbench/lbo \
  -H "Authorization: Bearer $WORKBENCH_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"mode":"explicit","target_ebitda":100000000,"exit_ebitda":120000000,"debt_paydown":250000000,"lbo_exit_mult":10}'
```

This second scenario uses lower leverage and exit EBITDA than the screenshot. With the defaults of 4.5× entry leverage, a five-year hold and 20% target IRR, the buyer contributes $401.88m in equity and borrows $450m. The resulting `data.ev` is about $851.88m, or 8.52× entry EBITDA. Post the same body to `lbo.xlsx` to download the workbook.

## Code and checks

[Request flow and design trade-offs](docs/architecture.md) · [Deployment](docs/deployment.md) · [Contributing](CONTRIBUTING.md) · [Report a vulnerability](SECURITY.md)

- [`index.py`](index.py) authenticates requests. [`app/routes.py`](app/routes.py) maps the 15 operations to handlers.
- [`app/models.py`](app/models.py) contains the bid and cash-flow calculations. [`app/workbooks.py`](app/workbooks.py) reads and writes XLSX in memory.
- [`app/market.py`](app/market.py) fetches and aligns observations. [`app/pricing.py`](app/pricing.py) computes option values, sensitivities and simulated paths.

Run `python -m unittest discover -s tests` in the activated environment. The tests use synthetic histories and mocked provider calls, not production credentials. They check model values, error responses, workbook formulas and cached cell values. They do not run a spreadsheet recalculation engine.

For deployment, `vercel.json` uses the Flask preset with `index:app`. Set `WORKBENCH_TOKEN` separately in each environment. Serve over HTTPS and rate-limit requests at your gateway. The JSON body limit is 256 KiB and the multipart limit is 5 MiB; your host may impose a smaller limit. Successful price histories and comparable snapshots are cached in memory for up to a minute per process. No database is required.

## Data and licensing

The [MIT license](LICENSE) covers the original code, not third-party market data, provider access or a license to redistribute quotes. The live-data functions use `yfinance` and Yahoo Finance search. [yfinance describes this access as intended for personal use](https://ranaroussi.github.io/yfinance/). Review [Yahoo's API terms](https://legal.yahoo.com/us/en/yahoo/terms/product-atos/apiforydn/index.html) and applicable exchange terms before use. Obtain appropriate permission or use a licensed feed before providing data to others. No provider datasets are bundled.

These are educational models, not investment advice. Prices and financial statements can be stale, incomplete or drawn from different dates. See the [model notes](docs/models.md) before interpreting a result.
