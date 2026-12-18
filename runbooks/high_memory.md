# High Memory: payment-worker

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
