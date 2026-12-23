# Contributing

This repository covers the Python API. The portfolio website is maintained separately. For a bug report, include the operation, a minimal synthetic request, expected result and actual result. For a pricing discrepancy, include units, date convention and the formula or reference value you used. [Report security issues privately](SECURITY.md).

1. Follow the [Python 3.12 setup](readme.md#run-locally). No live credentials are needed for tests.
2. Keep the change focused. Add a regression case in `tests/` using synthetic observations, not recorded provider data or client workbooks.
3. For model changes, document the assumption in [models.md](docs/models.md). Check an independent result or invariant, such as put–call parity or weights summing to one. Explain the tolerance. If an Excel export uses the same model, check the formula and cached value too.
4. Update the [API reference](docs/api.md) if inputs, defaults, units or responses change. Flag breaking changes in the pull request.
5. Run `python -m pip check` and `python -m unittest discover -s tests -v`. Include the results and a short reproduction in the pull request.
