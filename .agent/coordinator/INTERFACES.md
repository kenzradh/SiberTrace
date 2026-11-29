# Integration interfaces

## Invariants

- Python owns business rules, API, authorization, SQLite transactions, candidate/evidence provenance, and human review.
- SQLite remains source of truth. Python fallback remains available.
- Rust is computation-only and must not implement competing domain policy, persistence, scheduler, or resource governor.
- Go may supervise and manage resources only after agreement; one active scheduler and one resource governor across the application.
- Keep 13 existing modules. No live network/provider activation in RV-007.

## Rust proposal (not yet accepted by Agent 02)

- Boundary: Python calls a narrow native computation adapter using explicit input/output DTOs. Native core consumes immutable values and returns deterministic values; Python validates, stores and audits result.
- First benchmark target: consider isolated LSH candidate-pair computation only after Agent 02 profiles Python path; no Rust code or dependency integration before correctness gate and measured benefit.
- Acceptance: byte-for-byte or semantically exact differential test against Python reference, documented input bounds, no I/O/DB access, benchmark same fixture/host single-worker, Python fallback test.

## Go proposal (not yet accepted by Agent 04)

- Boundary: Go prototype may communicate via local stdio JSON-lines only in isolated experiment; Python remains sole scheduler until separate acceptance and owner approval.
- Message envelope proposal: `version`, `request_id`, `operation`, `payload`; response repeats `version`/`request_id` and contains `status`, `payload` or bounded `error`.
- Go must not write SQLite, duplicate policy/business decisions, launch external network work, or run a second production scheduler/governor.
- Acceptance: schema/versioning, malformed/oversized message rejection, cancellation/timeout semantics, process restart behavior, resource bounds, Python fallback, and proof only one scheduler/governor active.

No proposed contract authorizes production integration. Agent owners must confirm before their work is described as accepted.
