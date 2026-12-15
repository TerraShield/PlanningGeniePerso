# PlanningGenie — HTTP benchmark POC

This POC is isolated from the application and its business logic. It owns a
separate SQLite database on the server host's local disk. Never set
`BENCH_DB_PATH` to a UNC path or a mapped/network drive.

## Install

From the repository root, using a dedicated virtual environment:

```powershell
python -m venv .venv-bench
.\.venv-bench\Scripts\python.exe -m pip install -r bench\requirements.txt
```

## Start the server

The default bind address is loopback. For a LAN test, explicitly choose the
server's Ethernet address or `0.0.0.0` after the firewall rule has been reviewed.

```powershell
$env:BENCH_HOST = "0.0.0.0"
$env:BENCH_PORT = "8000"
$env:BENCH_DB_PATH = "D:\PlanningGenieBenchmark\http-poc.sqlite"
python -m uvicorn bench.server:app --host $env:BENCH_HOST --port $env:BENCH_PORT --workers 1
```

The database path above is an example of a local path on the server machine.
Do not place the active SQLite database on an SMB share.

## Health check

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
```

## Run the load generator

Run this from each client PC. The two clients should use distinct host labels.

```powershell
python bench\http_load.py --url http://SERVER-IP:8000 --host-label LOHAN_2025 --workers 2 --warmup 60 --duration 300 --write-percent 20
```

The client writes one JSON file per worker and a host summary beneath
`bench-results\`. Run three repetitions, preserving each output directory.

## Endpoints

- `GET /health`: liveness check.
- `POST /bench/write`: inserts a uniquely identified operation.
- `GET /bench/read`: reads a specific operation or aggregate count.

The first implementation is a measurement harness, not a production server.
It intentionally uses one Uvicorn worker so one server process owns the local
SQLite database during the POC.
