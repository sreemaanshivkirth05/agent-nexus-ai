# Execution lifecycle

1. The gateway authenticates the user, resolves the workspace and selected provider, applies concurrency limits, and commits the run, queued event and audit entry together. Repeating a submission with the same scoped idempotency key and unchanged payload returns the existing run.
2. The worker selects eligible work using `FOR UPDATE SKIP LOCKED`. PostgreSQL supplies a lease token. Heartbeat and result functions check that token and its expiration. An expired running job can be claimed for a bounded second attempt.
3. A run can wait for clarification. Its requester can provide a validated answer through the gateway. A settling attempt stores typed outputs and review findings. Cancellation can settle queued or paused work immediately, while active work records a cancellation request for the worker to observe.
4. The browser polls the authenticated event route using the last event ID and polls the current run. It can replay missed events after reconnect or reload. Polling follows the existing bearer-token refresh policy and stops when the view unmounts. A persisted runtime heartbeat distinguishes a current worker from a stale one. The gateway remains independently live.

Terminal outcomes include completed, partial, failed, cancelled and timed out. Delivery allows bounded reprocessing after an expired lease. A stale worker cannot publish to its replaced attempt. Current tools are read-only, which makes reprocessing safe. Exact-node restart and application-wide exactly-once semantics are outside Batch 5.

See [Database design](DATABASE_DESIGN.md) and [API contracts](API_CONTRACTS.md).
