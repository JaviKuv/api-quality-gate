# API Quality Gate

A lightweight, data-driven REST API regression testing tool with machine-readable results. It checks HTTP status codes, response headers, and JSON fields, and can capture values from one request for use in subsequent requests. It includes a small local inventory API based on synthetic data to demonstrate a realistic create/read/delete workflow and negative testing.

## Why this project?

Manual endpoint checks are repetitive and can miss regressions. This project turns those checks into version-controlled JSON scenarios, makes failures explicit, and exports JUnit XML and JSON so a CI pipeline can block a change when a contract fails. It is a portfolio demonstration, not an Eaton or UTEP production system; it uses no company data.

## Quick start

Requires Python 3.10+; the runner and tests use only the Python standard library. No credentials, API keys, or external services are required for the demo.

```bash
python -m unittest discover -s tests -v
```

In one terminal, start the sample service:

```bash
python -m quality_gate.demo --port 8000
```

In another terminal at the repository root:

```bash
python -m quality_gate.cli --base-url http://127.0.0.1:8000 --scenario scenarios/inventory.json --output reports
```

The provided scenario checks eight operations, including validation errors, duplicate records, and deletion. The runner prints a summary and writes `reports/results.json` and `reports/junit.xml`.

## Scenario format

```json
[
  {
    "name": "Create an item",
    "method": "POST",
    "path": "/items",
    "body": {"sku": "EXAMPLE-1", "quantity": 2},
    "expect": {
      "status": 201,
      "headers": {"Content-Type": "application/json"},
      "json": {"quantity": 2}
    },
    "capture": {"item_id": "id"}
  },
  {
    "name": "Retrieve created item",
    "method": "GET",
    "path": "/items/${item_id}",
    "expect": {"status": 200, "json": {"sku": "EXAMPLE-1"}}
  }
]
```

- Cases execute in order; captured JSON fields are available to later cases only after the current case passes.
- `expect.status` is required. `expect.headers` checks substrings case-insensitively. `expect.json` compares exact values by dotted path (e.g. `items.0.id`).
- Optional `headers` and `body` configure requests. Avoid committing authentication secrets or sensitive test data.
- Timeouts and HTTP failures are reported per case. Redirects are not followed; response bodies are capped at 1 MiB.
- Exit codes: `0` all passed; `1` test failures; `2` invalid configuration or report output failure.

## Design

```text
JSON scenario -> validation -> sequential HTTP runner -> assertions/captures
                                                        |
                                        console + JSON + JUnit XML
```

| Folder | Purpose |
| --- | --- |
| `quality_gate/` | Scenario loader, HTTP runner, report generation, CLI, sample API |
| `scenarios/` | Inventory API regression workflow |
| `tests/` | Unit and live loopback integration tests |
| `.github/workflows/` | GitHub Actions matrix and report artifacts |

## Tradeoffs and limitations

The standard-library implementation makes setup simple and transparent. It is deliberately sequential to support dependent CRUD tests and avoid concurrency-related test flakiness. Execution duration is recorded for diagnostics, not a performance SLA. This is a lightweight contract runner rather than a JSON Schema validator, browser automation suite, or load tester. The demo's state is in memory and is reset on restart. Only use scenarios on systems you own or are authorized to test; create/delete scenarios mutate the target service.
