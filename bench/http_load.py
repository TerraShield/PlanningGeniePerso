"""Concurrent HTTP load generator; writes one JSON result per worker."""
from __future__ import annotations

import argparse
import json
import math
import re
import socket
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean
from typing import Any

import httpx


def percentile(values: list[float], percent: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil((percent / 100) * len(ordered)) - 1)
    return ordered[index]


def run_worker(
    base_url: str,
    worker_id: str,
    duration: float,
    warmup: float,
    write_percent: int,
    output_dir: Path,
) -> dict[str, Any]:
    latencies_ms: list[float] = []
    errors = 0
    measured_writes = 0
    measured_reads = 0
    warmup_writes = 0
    warmup_reads = 0
    warmup_requests = 0
    last_operation_id: str | None = None
    client = httpx.Client(base_url=base_url, timeout=15.0)
    started = time.perf_counter()
    measure_at = started + warmup
    deadline = measure_at + duration

    try:
        while time.perf_counter() < deadline:
            is_write = (warmup_writes + warmup_reads + measured_writes + measured_reads) % 100 < write_percent
            operation_id = f"{worker_id}-{uuid.uuid4().hex}"
            request_started = time.perf_counter()
            try:
                if is_write:
                    response = client.post(
                        "/bench/write",
                        json={
                            "operation_id": operation_id,
                            "worker_id": worker_id,
                            "payload": "planninggenie-http-benchmark",
                        },
                    )
                else:
                    params = {"operation_id": last_operation_id} if last_operation_id else {}
                    response = client.get("/bench/read", params=params)
                response.raise_for_status()
                if is_write:
                    last_operation_id = operation_id
            except (httpx.HTTPError, ValueError):
                errors += 1

            elapsed_ms = (time.perf_counter() - request_started) * 1000
            if request_started >= measure_at:
                latencies_ms.append(elapsed_ms)
                if is_write:
                    measured_writes += 1
                else:
                    measured_reads += 1
            else:
                warmup_requests += 1
                if is_write:
                    warmup_writes += 1
                else:
                    warmup_reads += 1
    finally:
        client.close()

    result = {
        "host": socket.gethostname(),
        "worker_id": worker_id,
        "base_url": base_url,
        "warmup_seconds": warmup,
        "measurement_seconds": duration,
        "requests": len(latencies_ms),
        "writes": measured_writes,
        "reads": measured_reads,
        "warmup_writes": warmup_writes,
        "warmup_reads": warmup_reads,
        "errors": errors,
        "warmup_requests": warmup_requests,
        "throughput_requests_per_second": len(latencies_ms) / duration,
        "latency_ms": {
            "p50": percentile(latencies_ms, 50),
            "p95": percentile(latencies_ms, 95),
            "p99": percentile(latencies_ms, 99),
            "max": max(latencies_ms) if latencies_ms else None,
            "mean": mean(latencies_ms) if latencies_ms else None,
        },
        "started_unix": time.time() - (time.perf_counter() - started),
        "finished_unix": time.time(),
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{worker_id}.json"
    output_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Server base URL, e.g. http://192.168.1.126:8000")
    parser.add_argument("--role", choices=("worker",), default="worker")
    parser.add_argument("--run-id", default=None, help="Shared identifier for this benchmark run")
    parser.add_argument("--host-label", default=socket.gethostname())
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--warmup", type=int, default=60)
    parser.add_argument("--duration", type=int, default=300)
    parser.add_argument("--write-percent", type=int, default=20)
    parser.add_argument("--output", type=Path, default=Path("bench-results"))
    args = parser.parse_args()

    if args.workers < 1:
        parser.error("--workers must be at least 1")
    if args.warmup < 0 or args.duration < 1:
        parser.error("--warmup must be >= 0 and --duration must be >= 1")
    if not 0 <= args.write_percent <= 100:
        parser.error("--write-percent must be between 0 and 100")

    run_id = args.run_id or uuid.uuid4().hex[:12]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", run_id):
        parser.error("--run-id must be 1-64 characters: letters, digits, '_' or '-'")

    base = args.output / args.host_label / run_id
    barrier = threading.Barrier(args.workers)

    def launch(index: int) -> dict[str, Any]:
        worker_id = f"{args.host_label}-{run_id}-{args.role}-worker-{index + 1}"
        barrier.wait()
        return run_worker(
            args.url.rstrip("/"),
            worker_id,
            args.duration,
            args.warmup,
            args.write_percent,
            base,
        )

    print(f"Starting role={args.role}, run_id={run_id}, host={args.host_label}, workers={args.workers}")
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        results = list(executor.map(launch, range(args.workers)))

    summary = {
        "role": args.role,
        "run_id": run_id,
        "host": args.host_label,
        "url": args.url,
        "workers": len(results),
        "requests": sum(item["requests"] for item in results),
        "errors": sum(item["errors"] for item in results),
        "writes": sum(item["writes"] for item in results),
        "reads": sum(item["reads"] for item in results),
        "warmup_writes": sum(item["warmup_writes"] for item in results),
        "warmup_reads": sum(item["warmup_reads"] for item in results),
        "worker_results": results,
    }
    (base / "host-summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
