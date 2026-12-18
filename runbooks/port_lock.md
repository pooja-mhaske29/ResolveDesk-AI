# Port Lock: billing-api

## Verify the error

1. Confirm that `billing-api` is down and that its configured port is 8080.
2. Check whether a process is listening on port 8080. On Windows, run `netstat -ano | findstr :8080` and note the PID in the listening row. On Linux, use `ss -ltnp 'sport = :8080'`.
3. Inspect the reported process before taking action. On Windows, use `tasklist /FI "PID eq <PID>"`; on Linux, use `ps -fp <PID>`. Verify that it belongs to the expected service and is not an unrelated process. A PID in an old log may have been reused.
4. If no process is listening, check the service logs and configuration for a bind failure or an incorrect port rather than terminating a process.

## Safely restart the service

1. Follow the service owner's change and approval procedure. If this is production, notify the on-call owner and drain traffic when the deployment supports it.
2. Prefer the normal service manager or deployment platform to stop and start `billing-api`. Do not kill a process based only on the PID in the error message.
3. Confirm port 8080 is available, start the service, and verify its health check and logs.
4. Record the action and approver in the audit log. Escalate if the port remains occupied or the service fails its health check.
