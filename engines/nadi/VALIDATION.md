# NADI validation record

Standalone Go supervisor prototype. Not wired into Python production pipeline.
Python remains owner of SQLite transactions, authorization, leases, fencing,
checkpoints and business outcomes.

## Current validation

- Toolchain: Go 1.27.4 linux/amd64 from `/home/rooft26/.local/go/bin/go`.
- Source set copied to a private scratch directory and checksum-recorded before
  validation; no module download (`GOPROXY=off`, `GOSUMDB=off`, `GOTOOLCHAIN=local`).
- Bounded environment: `GOMAXPROCS=2`, `GOFLAGS=-p=1`; validation serialized under
  `/tmp/opencode/sibertrace-benchmark.lock`.
- `gofmt -l *.go`: empty output.
- `go vet ./...`: PASS.
- `go build`: PASS.
- `go test -count=1 ./...`: PASS, package 0.040s.
- `go test -race -count=1 ./...`: PASS, package 1.071s.
- `go test -run '^$' -bench . -benchmem -benchtime=200ms ./...`: PASS.
  Measurements: HealthProtocol 53,781 ns/op, 7,424 B/op, 45 allocs/op;
  SyntheticWorker 6,507 ns/op, 0 B/op, 0 allocs/op; CommandOverhead
  1,043,285 ns/op, 17,136 B/op, 87 allocs/op; GovernorCapacity 10.35 ns/op,
  0 B/op, 0 allocs/op; HardwareSnapshot 515,290 ns/op, 234,752 B/op,
  580 allocs/op. These are microbenchmarks of prototype functions, not whole-app
  speedup claims.

Raw logs, source checksums and executable checksum: `/tmp/opencode/prime-nadi.5oD86H7o`.
Validation is not independent review, production acceptance, Windows lifecycle
verification, or proof of hard OS resource quotas. Prototype has no queued
backpressure; capacity saturation rejects work. No Rust integration or Python
production scheduler changes.
