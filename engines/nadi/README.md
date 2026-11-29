# Nadi prototype

Standalone Go process supervisor prototype. Not wired into SiberTrace's Python
pipeline and not approved for production. Python remains owner of jobs, SQLite,
leases, fencing, retry, checkpoints, authorization, and business results.

## Protocol

STDIO JSON Lines, UTF-8, version 1, maximum frame 64 KiB. Each request has
`version`, `id`, `type`, and optional `payload`. Responses have `version`, `id`,
`status`, optional `payload`, or structured `error {code,message}`. Protocol
responses use stdout; diagnostics use JSON lines on stderr. No TCP listener.

Requests: `hello`, `health`, `hardware`, `resource.snapshot`,
`worker.capacity`, `resource.configure`, `task.start`, `task.status`,
`task.cancel`, `shutdown`.
Task requests accept synthetic iteration count only. Child executable is this
binary with fixed `worker` subcommand and one validated integer argument.
Duplicate request IDs are rejected within a bounded recent-ID set. There are no
implicit retries. Process exit is not a business-success signal.

## Run

```sh
go test ./...
go test -race ./...
go test -bench=. -benchmem ./...
go run .
```

Send one JSON object per line. Example: `{"version":1,"id":"h1","type":"health"}`.
Send `shutdown` or close stdin to stop. Interrupt and SIGTERM also trigger
shutdown. Go toolchain version 1.22 or newer required.

## Resource data

Linux memory/process-memory and CPU feature readings use `/proc` when available.
CPU usage, physical core count, storage, GPU/VRAM, and thermal readings currently
report unavailable rather than fabricated measurements. Resource ceilings are
soft local targets, not OS-enforced limits. Prototype has no pending queue;
`worker.capacity` reports queue capacity zero and saturated starts fail fast.

## Limits and gates

No SQLite access, Python integration, production task IDs, arbitrary commands,
GPU work, hard OS resource limits, distributed lease/fencing, or Rust execution.
Unix cancellation targets the worker process group; Windows cancellation kills
the direct child only, so descendant-process containment still needs platform
validation or a Windows Job Object implementation before production use.
No benchmark claims until commands actually run on a host with Go installed.
Production cutover needs RV-007 correctness review, Agent 01 ownership and
telemetry agreement, Agent 02 benchmark/thread budget, Agent 03 independent
verification, measured evidence, and explicit approval.
