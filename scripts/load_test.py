"""Repeatable HTTP load test for TrustTable's deterministic mock runtime."""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import statistics
import time
from typing import Any

import httpx


def percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = (len(ordered) - 1) * quantile
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return round(ordered[lower], 3)
    return round(ordered[lower] + (ordered[upper] - ordered[lower]) * (rank - lower), 3)


async def run(args: argparse.Namespace) -> dict[str, Any]:
    limits = httpx.Limits(max_connections=args.concurrency, max_keepalive_connections=args.concurrency)
    timeout = httpx.Timeout(args.timeout)
    latencies: list[float] = []
    failures: list[dict[str, Any]] = []
    requests = 0
    workflows = 0
    workflow_failures = 0
    request_failures = 0
    started_at = datetime.now(timezone.utc)
    start = time.perf_counter()
    deadline = start + args.duration

    async with httpx.AsyncClient(base_url=args.base_url, timeout=timeout, limits=limits) as client:
        runtime_response = await client.get("/api/runtime")
        runtime_response.raise_for_status()
        runtime = runtime_response.json()
        if runtime.get("mode") != "mock":
            raise RuntimeError(f"Refusing to load-test runtime mode {runtime.get('mode')!r}; expected 'mock'.")
        model_ids = [model["model_id"] for model in runtime.get("models", [])]
        if not model_ids:
            raise RuntimeError("Mock runtime did not report any model IDs.")
        prompt_response = await client.get("/api/mock/demo-prompt")
        prompt_response.raise_for_status()
        prompt = prompt_response.json()["prompt"]

        async def request(method: str, path: str, **kwargs: Any) -> httpx.Response:
            nonlocal requests, request_failures
            requests += 1
            before = time.perf_counter()
            try:
                response = await client.request(method, path, **kwargs)
                latencies.append((time.perf_counter() - before) * 1000)
                if response.is_error:
                    request_failures += 1
                    if len(failures) < 20:
                        failures.append({"status": response.status_code, "method": method, "path": path,
                                         "detail": response.text[:200]})
                return response
            except httpx.HTTPError as error:
                latencies.append((time.perf_counter() - before) * 1000)
                request_failures += 1
                if len(failures) < 20:
                    failures.append({"error": type(error).__name__, "method": method, "path": path})
                raise

        # The in-memory app retains sessions and caps them at 128. Create one
        # fresh session per virtual user, then exercise repeatable idempotent
        # actions on that session for the timed portion of the run.
        session_ids = []
        for _ in range(args.concurrency):
            response = await request("POST", "/api/sessions", json={"prompt": prompt})
            response.raise_for_status()
            session_id = response.json()["session_id"]
            response = await request("POST", f"/api/sessions/{session_id}/extract")
            response.raise_for_status()
            session_ids.append(session_id)

        # Exclude session initialization from timed request volume and latency.
        requests = 0
        request_failures = 0
        latencies.clear()
        failures.clear()
        started_at = datetime.now(timezone.utc)
        start = time.perf_counter()
        deadline = start + args.duration

        async def one_workflow(session_id: str) -> bool:
            nonlocal workflows, workflow_failures
            workflows += 1
            try:
                for model_id in model_ids:
                    for action in ("confirm", "solve", "verify"):
                        response = await request("POST", f"/api/sessions/{session_id}/models/{model_id}/{action}")
                        response.raise_for_status()
                response = await request("GET", f"/api/sessions/{session_id}/compare")
                response.raise_for_status()
                return True
            except (httpx.HTTPError, KeyError, ValueError) as error:
                workflow_failures += 1
                if len(failures) < 20:
                    failures.append({"workflow_error": type(error).__name__})
                return False

        async def worker(session_id: str) -> None:
            while time.perf_counter() < deadline:
                if not await one_workflow(session_id):
                    break

        await asyncio.gather(*(worker(session_id) for session_id in session_ids))

    elapsed = time.perf_counter() - start
    completed_at = datetime.now(timezone.utc)
    return {
        "started_at": started_at.isoformat(),
        "completed_at": completed_at.isoformat(),
        "configuration": {
            "base_url": args.base_url,
            "runtime_mode": runtime["mode"],
            "model_ids": model_ids,
            "duration_seconds": args.duration,
            "actual_elapsed_seconds": round(elapsed, 3),
            "concurrency": args.concurrency,
            "request_timeout_seconds": args.timeout,
            "setup_requests_excluded": 2 * args.concurrency + 2,
            "workflow": "confirm/solve/verify every mock model, then compare on one pre-created session per user",
            "ai_provider_requests": 0,
        },
        "results": {
            "workflows_started": workflows,
            "workflow_failures": workflow_failures,
            "http_requests": requests,
            "http_failures": request_failures,
            "requests_per_second": round(requests / elapsed, 3) if elapsed else 0,
            "response_time_ms": {
                "min": round(min(latencies), 3) if latencies else None,
                "mean": round(statistics.fmean(latencies), 3) if latencies else None,
                "p50": percentile(latencies, 0.50),
                "p95": percentile(latencies, 0.95),
                "p99": percentile(latencies, 0.99),
                "max": round(max(latencies), 3) if latencies else None,
                "samples": len(latencies),
            },
            "failures": failures,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--duration", type=float, default=30, help="Run duration in seconds (default: 30).")
    parser.add_argument("--concurrency", type=int, default=5, help="Concurrent virtual users (default: 5).")
    parser.add_argument("--timeout", type=float, default=10, help="Per-request timeout in seconds (default: 10).")
    parser.add_argument("--output", type=Path, help="Optional path for a JSON report.")
    args = parser.parse_args()
    if args.duration <= 0 or args.concurrency <= 0 or args.timeout <= 0:
        parser.error("duration, concurrency and timeout must be greater than zero")
    try:
        report = asyncio.run(run(args))
    except (httpx.HTTPError, RuntimeError) as error:
        parser.exit(2, f"Load test could not run: {error}\n")
    rendered = json.dumps(report, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
