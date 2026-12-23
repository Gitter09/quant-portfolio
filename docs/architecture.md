# Architecture

```mermaid
flowchart TD
    S[Trusted client] --> A
    B[Portfolio browser] --> G[Optional Cloudflare gateway: private portfolio, not bundled]
    G -->|Server-side bearer token| A[Flask index.py: authenticate and limit request size]
    A --> R[POST app/routes.py: parse JSON or multipart and dispatch]
    R --> M[Manual path: LBO, DCF and workbooks]
    R --> P[Provider path: app/market.py]
    P <-->|Quotes, histories and financials| Y[Yahoo Finance via yfinance]
    M --> J[app/inputs.py: clean results and build JSON envelope]
    P --> J
    M --> X[In-memory XLSX attachment]
    A -->|HTTP exceptions| E[JSON error boundary in index.py]
    R -->|HTTP exceptions| E
    P -->|Provider failure mapped to Failure| F[JSON error boundary in routes.py]
    R -->|Validation or unexpected operation error| F
    J --> O[Response: no-store; JSON gzip when accepted and large enough]
    X --> O
    E --> O
    F --> O
```

`app/models.py` evaluates LBO and DCF scenarios from supplied inputs, without fetching prices. `app/workbooks.py` handles XLSX imports and exports in memory. Provider operations can combine live data with supplied assumptions; for example, private-company comparables still fetch public peer data. Pricing routines in `app/pricing.py` do not fetch data themselves.

Success JSON contains `data`, `source`, `asOf` and `currency`. Result cleanup converts NumPy values to JSON-compatible types, dates to ISO strings and non-finite numbers to `null`. XLSX downloads are not JSON. Flask marks responses `no-store` and may gzip JSON at or above 4 KiB.

Validation errors carry field details when available. The provider wrapper maps upstream rate limits, failures and timeouts to `429`, `502` and `504`. Unexpected operation errors log the operation and exception type and return a generic `500`. Infrastructure errors outside Flask need not use the API envelope.

No database or persistent workbook storage is required. In-memory uploads consume function memory; per-process market caches are not shared or durable. Manual calculations avoid provider outages; live results depend on provider availability and data quality. A gateway can keep the token off the browser and rate-limit traffic routed through it; direct origin traffic does not get those limits.
