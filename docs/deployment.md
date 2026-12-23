# Deployment

1. Create a **separate Vercel project** rooted at this backend, not the portfolio. Use the checked-in Flask preset (`vercel.json`), Python 3.12 (`.python-version`) and `requirements.txt`. Vercel loads `index:app`; no frontend build or database is required.
2. Set a strong random `WORKBENCH_TOKEN` in Vercel's Production environment **before deploying**; Flask refuses to start without it. Set different tokens for Preview and local development. Keep tokens out of the repo, build output, logs and browser code. Deploy Production from the dashboard or run `vercel --prod` from the linked backend root.
3. Call the standalone HTTPS URL from a trusted client using the Production token. For a browser integration, keep the upstream bearer token in an optional server-side gateway's secret store and inject it only on gateway-to-backend requests. The portfolio's Cloudflare gateway is not bundled. Keep any client-facing gateway credential separate from the backend token. Rate-limit public traffic and monitor usage; a gateway alone does not block access to the Vercel origin. Restrict the origin separately if all traffic must pass through the gateway.

Flask limits JSON bodies to 256 KiB and multipart bodies to 5 MiB and four parts; Vercel may reject smaller requests before Flask sees them. Uploads and exports use memory. On Vercel, the yfinance timezone cache uses temporary storage; do not rely on it surviving invocations.

## Production smoke check

Set `BASE_URL` to the deployed HTTPS origin (no trailing slash) and load the matching `WORKBENCH_TOKEN` into your shell from a secret store. Do not use verbose curl or shell tracing.

```sh
curl -sS -o /dev/null -w '%{http_code}\n' \
  "$BASE_URL/api/workbench/sample-lbo" -H 'Content-Type: application/json' -d '{}'

curl --fail-with-body -sS -D - -o sample-lbo.xlsx \
  "$BASE_URL/api/workbench/sample-lbo" \
  -H "Authorization: Bearer $WORKBENCH_TOKEN" \
  -H 'Content-Type: application/json' -d '{}'
```

Expect `401` without the token and `200` with an XLSX attachment; open the workbook to verify it. Use the [API examples](api.md) to verify JSON LBO output and the workbook import round trip. If enabling live data, post `{"q":"AAPL"}` to `search` and verify an equity match separately.
