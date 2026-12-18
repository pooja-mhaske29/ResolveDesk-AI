import sqlite3
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = BASE_DIR / "it_system.db"
RUNBOOKS_DIR = BASE_DIR / "runbooks"


def initialize_environment():
    RUNBOOKS_DIR.mkdir(exist_ok=True)

    with sqlite3.connect(DATABASE_PATH) as connection:
        cursor = connection.cursor()
        cursor.execute("DROP TABLE IF EXISTS services")
        cursor.execute("DROP TABLE IF EXISTS audit_logs")
        cursor.execute(
            """
            CREATE TABLE services (
                name TEXT PRIMARY KEY,
                status TEXT,
                port INTEGER,
                error_log TEXT
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT,
                action TEXT,
                approved_by TEXT
            )
            """
        )
        cursor.executemany(
            "INSERT INTO services (name, status, port, error_log) VALUES (?, ?, ?, ?)",
            [
                (
                    "billing-api",
                    "DOWN",
                    8080,
                    "ERROR: Port 8080 locked by zombie process PID 4321; connection refused",
                ),
                ("auth-service", "RUNNING", 8001, "INFO: Service healthy"),
                (
                    "payment-worker",
                    "DEGRADED",
                    9000,
                    "WARN: Memory usage at 94%; cache flush and restart required",
                ),
            ],
        )

    (RUNBOOKS_DIR / "port_lock.md").write_text(
        """# Port Lock: billing-api

## Verify the error

1. Confirm that `billing-api` is down and that its configured port is 8080.
2. Check whether a process is listening on port 8080. On Windows, run `netstat -ano | findstr :8080` and note the PID in the listening row. On Linux, use `ss -ltnp 'sport = :8080'`.
3. Inspect the reported process before taking action. On Windows, use `tasklist /FI \"PID eq <PID>\"`; on Linux, use `ps -fp <PID>`. Verify that it belongs to the expected service and is not an unrelated process. A PID in an old log may have been reused.
4. If no process is listening, check the service logs and configuration for a bind failure or an incorrect port rather than terminating a process.

## Safely restart the service

1. Follow the service owner's change and approval procedure. If this is production, notify the on-call owner and drain traffic when the deployment supports it.
2. Prefer the normal service manager or deployment platform to stop and start `billing-api`. Do not kill a process based only on the PID in the error message.
3. Confirm port 8080 is available, start the service, and verify its health check and logs.
4. Record the action and approver in the audit log. Escalate if the port remains occupied or the service fails its health check.
""",
        encoding="utf-8",
    )
    (RUNBOOKS_DIR / "high_memory.md").write_text(
        """# High Memory: payment-worker

## Diagnose the warning

1. Confirm that `payment-worker` is degraded and note the reported 94% memory usage.
2. Check current system and process memory in Task Manager or Resource Monitor on Windows, or with `free -h` and `ps` on Linux. Confirm the worker's PID and whether memory use is still increasing.
3. Review worker logs, queue depth, recent deployments, and cache metrics. Look for an unusual workload, a growing queue, or a cache that is not releasing memory.
4. If memory pressure is severe or the cause is unclear, notify the service owner before restarting; capture relevant metrics and logs first.

## Flush the cache and restart

1. Get the required approval and follow the service's change procedure. Pause or drain incoming work if supported, and ensure queued jobs will be retained.
2. Flush the worker cache using its documented application or operations procedure. Avoid deleting cache files or data directories by hand.
3. Restart `payment-worker` through its normal service manager or deployment platform. Do not terminate an arbitrary process based only on a PID.
4. Verify that the worker is healthy, memory use falls, and queued work is processing normally. Monitor for recurrence and record the action and approver in the audit log.
""",
        encoding="utf-8",
    )


if __name__ == "__main__":
    initialize_environment()
    print("IT troubleshooting environment initialized successfully.")