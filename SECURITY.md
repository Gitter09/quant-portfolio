# Security reports

Use [GitHub's private vulnerability reporting form](https://github.com/Gitter09/quant-portfolio/security/advisories/new) for vulnerabilities in the Python API. Please don't post sensitive details in public issues or pull requests.

Include the affected revision and operation, expected and actual behavior, and a minimal local reproduction using synthetic data. Remove authorization headers, personal information and proprietary workbook contents. Test only on an instance you control, not the live portfolio or third-party data providers.

Deployments should use separate, random `WORKBENCH_TOKEN` values for each environment. If a token leaks, rotate it at the backend and its trusted callers. Removing a committed token from the latest revision does not invalidate it. See the [deployment guide](docs/deployment.md) for the gateway boundary and smoke checks.
