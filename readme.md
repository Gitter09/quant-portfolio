# Financial workbench API

How much can a buyer pay today and still earn 20% a year? This Python API works backwards from an exit valuation to a maximum bid. It also models discounted cash flow, comparable companies, portfolio allocation, risk, options, trading pairs and credit.

[API reference and curl examples](docs/api.md) · [Model assumptions and limitations](docs/models.md) · [MIT license](LICENSE)

This repository contains the Flask backend, not the portfolio website. The examples use synthetic inputs. You can run the valuation models, generate editable Excel workbooks and run the tests without a market feed.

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

With the defaults of 4.5× entry leverage, a five-year hold and 20% target IRR, the buyer contributes $401.88m in equity and borrows $450m. The resulting `data.ev` is about $851.88m, or 8.52× entry EBITDA. The response includes a sensitivity grid. Post the same body to `lbo.xlsx` to download the workbook.

## Code and checks

- [`index.py`](index.py) authenticates requests. [`app/routes.py`](app/routes.py) maps the 15 operations to handlers.
- [`app/models.py`](app/models.py) contains the bid and cash-flow calculations. [`app/workbooks.py`](app/workbooks.py) reads and writes XLSX in memory.
- [`app/market.py`](app/market.py) fetches and aligns observations. [`app/pricing.py`](app/pricing.py) computes option values, sensitivities and simulated paths.

Run `python -m unittest discover -s tests` in the activated environment. The tests use synthetic histories and mocked provider calls, not production credentials. They check model values, error responses, workbook formulas and cached cell values. They do not run a spreadsheet recalculation engine.

For deployment, `vercel.json` uses the Flask preset with `index:app`. Set `WORKBENCH_TOKEN` separately in each environment. Serve over HTTPS and rate-limit requests at your gateway. The JSON body limit is 256 KiB and the multipart limit is 5 MiB; your host may impose a smaller limit. Successful price histories and comparable snapshots are cached in memory for up to a minute per process. No database is required.

## Data and licensing

The [MIT license](LICENSE) covers the original code, not third-party market data, provider access or a license to redistribute quotes. The live-data functions use `yfinance` and Yahoo Finance search. [yfinance describes this access as intended for personal use](https://ranaroussi.github.io/yfinance/). Review [Yahoo's API terms](https://legal.yahoo.com/us/en/yahoo/terms/product-atos/apiforydn/index.html) and applicable exchange terms before use. Obtain appropriate permission or use a licensed feed before providing data to others. No provider datasets are bundled.

These are educational models, not investment advice. Prices and financial statements can be stale, incomplete or drawn from different dates. See the [model notes](docs/models.md) before interpreting a result.
