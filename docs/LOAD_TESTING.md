# Mock mode load test

This load test sends the full session workflow to the FastAPI app while it is running with deterministic mock providers. It checks `/api/runtime` first and refuses to run unless the reported mode is `mock`. No provider credentials are needed and live AI calls are not made.

## Run

In one PowerShell terminal, start the API with mock mode explicitly selected:

```powershell
$env:TAIP_LIVE_AI = "false"
uv run uvicorn taip.application.api:app --host 127.0.0.1 --port 8000
```

In a second terminal from the repository root, run the load profile:

```powershell
uv run python scripts/load_test.py --duration 30 --concurrency 5 --output reports/load-test-results.json
```

The default profile also targets `http://127.0.0.1:8000` and uses a 10 second per-request timeout. Setup creates and extracts one session per virtual user before timing begins. Each user then repeatedly confirms/solves/verifies all available mock models and fetches the comparison. Reusing these sessions keeps the run within the in-memory repository's 128-session cap. Change `--duration`, `--concurrency`, `--timeout`, or `--base-url` to define another profile. The script prints the JSON report and writes the same report to the optional output path.

The report includes the start and end times, profile configuration, elapsed duration, timed HTTP request volume, workflow and request failures, throughput, and min/mean/p50/p95/p99/max response times. Percentiles use linear interpolation and include every timed API request. `setup_requests_excluded` records runtime checks and session initialization requests, which are outside the timed interval. `ai_provider_requests` is zero by design because mock mode is enforced before the run.

## Recorded run

The committed JSON result in [`reports/load-test-results.json`](../reports/load-test-results.json) records the profile and outcome from a local run. Results describe this machine and checkout; rerun the command to measure a different environment or code revision.
