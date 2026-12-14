"""Benchmark a live QPS ERP instance.

This script starts nothing. Point it at a running uvicorn server:

    python scripts/bench.py --base-url http://127.0.0.1:8000

Measured latencies include HTTP client overhead on loopback and are therefore an
upper bound on server time.
"""

import argparse
import asyncio
import json
import statistics
import sys
import time
from uuid import uuid4

import httpx


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 3)
    rank = (len(ordered) - 1) * pct
    lower = int(rank)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = rank - lower
    return round(ordered[lower] + (ordered[upper] - ordered[lower]) * fraction, 3)


def summarize(endpoint: str, latencies: list[float], errors: int, wall_seconds: float) -> dict:
    return {
        "endpoint": endpoint,
        "requests": len(latencies) + errors,
        "ok": len(latencies),
        "errors": errors,
        "rps": round(len(latencies) / wall_seconds, 2) if wall_seconds > 0 else 0.0,
        "mean_ms": round(statistics.fmean(latencies), 3) if latencies else 0.0,
        "p50_ms": percentile(latencies, 0.50),
        "p95_ms": percentile(latencies, 0.95),
        "p99_ms": percentile(latencies, 0.99),
        "min_ms": round(min(latencies), 3) if latencies else 0.0,
        "max_ms": round(max(latencies), 3) if latencies else 0.0,
    }


async def run(args: argparse.Namespace) -> dict:
    limits = httpx.Limits(max_connections=args.concurrency + 4, max_keepalive_connections=args.concurrency + 4)
    async with httpx.AsyncClient(
        base_url=args.base_url.rstrip("/"), timeout=args.timeout, limits=limits
    ) as client:
        if args.token:
            token = args.token
        else:
            login = await client.post(
                "/api/v1/auth/login",
                json={"email": args.email, "password": args.password},
            )
            if login.status_code != 200:
                raise SystemExit(f"Login failed: {login.status_code} {login.text}")
            token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        health = await client.get("/healthz/ready")
        if health.status_code != 200:
            raise SystemExit(f"Server not ready: {health.status_code} {health.text}")

        for _ in range(5):
            await client.get(args.read_path, headers=headers)
            await client.post(
                args.write_path,
                headers=headers,
                json=bench_customer_payload(),
            )

        semaphore = asyncio.Semaphore(args.concurrency)

        async def timed_get() -> tuple[float | None, bool]:
            async with semaphore:
                started = time.perf_counter()
                response = await client.get(args.read_path, headers=headers)
                elapsed = (time.perf_counter() - started) * 1000.0
                return (elapsed, True) if response.status_code == 200 else (None, False)

        async def timed_post() -> tuple[float | None, bool]:
            async with semaphore:
                started = time.perf_counter()
                response = await client.post(
                    args.write_path, headers=headers, json=bench_customer_payload()
                )
                elapsed = (time.perf_counter() - started) * 1000.0
                return (elapsed, True) if response.status_code == 201 else (None, False)

        async def phase(worker, count: int) -> tuple[list[float], int, float]:
            started = time.perf_counter()
            results = await asyncio.gather(*(worker() for _ in range(count)))
            wall = time.perf_counter() - started
            latencies = [lat for lat, ok in results if ok and lat is not None]
            errors = sum(1 for _, ok in results if not ok)
            return latencies, errors, wall

        read_latencies, read_errors, read_wall = await phase(timed_get, args.requests)
        write_latencies, write_errors, write_wall = await phase(timed_post, args.write_requests)

    return {
        "base_url": args.base_url,
        "concurrency": args.concurrency,
        "read": summarize(f"GET {args.read_path}", read_latencies, read_errors, read_wall),
        "write": summarize(
            f"POST {args.write_path}", write_latencies, write_errors, write_wall
        ),
    }


def bench_customer_payload() -> dict:
    suffix = uuid4().hex[:12]
    return {
        "code": f"BENCH-{suffix}",
        "name": f"Bench Customer {suffix}",
        "email": f"bench-{suffix}@example.com",
        "credit_limit": 1000,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark a running QPS ERP API")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--email", default="admin@qps.local")
    parser.add_argument("--password", default="AdminPass123!")
    parser.add_argument("--token", default=None)
    parser.add_argument("--read-path", default="/api/v1/reports/sales-by-month")
    parser.add_argument("--write-path", default="/api/v1/customers")
    parser.add_argument("--requests", type=int, default=400)
    parser.add_argument("--write-requests", type=int, default=150)
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()
    result = asyncio.run(run(args))
    print(json.dumps(result, indent=2))
    errors = result["read"]["errors"] + result["write"]["errors"]
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
