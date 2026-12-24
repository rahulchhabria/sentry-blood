# Roadmap

Estimates are implementation time, excluding external review and soak periods.
Each milestone lands through a reviewed PR with the required CI check green.
Do not call a release complete until its acceptance criteria have evidence.

| Milestone | Deliverable | Effort | Current state |
| --- | --- | --- | --- |
| v0.1 — Verified | Hosted ingestion tests, CI, protocol validation | 1–2 days | Implemented; local and hosted checks pass; merge gated by CI |
| v0.2 — Reliable | Background delivery, shutdown, retries, client reports | 4–7 days | Bounded queue and explicit flush exist; worker/lifecycle/reporting remain |
| v0.3 — Useful | Privacy controls, hooks, scopes, grouping, stack traces | 5–8 days | Minimal privacy defaults and crash parsing exist; richer controls remain |
| v0.4 — Hardened | Mature TLS transport, compatibility and stress testing | 4–7 days | Local TLS fixture exists; transport remains unaudited |
| v0.5 — Observability | Structured logs, tracing, HTTP instrumentation | 2–4 weeks | Error-log bridge exists; native logs and tracing remain |

## v0.1 — Verified

- Run `blood check`, all tests, native memory guards, VM parser fuzzing and compiled
  HTTP/HTTPS tests in PR CI using the exact Blood 0.0.20 toolchain and lockfile.
- Independently validate envelope framing, UTF-8 byte lengths, IDs, timestamps,
  authentication, privacy defaults and opt-in details against the Sentry protocol.
- Confirm processed caught errors, crashes and Unicode messages in a dedicated
  hosted QA project. A 2xx ingestion response alone is insufficient.
- Protect main with required pull requests, the CI check, resolved conversations,
  and disabled force-pushes/deletion, including admins.
- Keep hosted tests manual and credentials out of pull-request jobs. Document any
  missing secret setup separately from local hosted test results.

## v0.2 — Reliable

- Add an opt-in worker with explicit ownership and lifetime. Capture must enqueue
  without network I/O. Bound memory by both event count and serialized bytes.
- Define `flush(timeout)` and idempotent `shutdown(timeout)` results, reject captures
  after shutdown, and join workers without holding queue locks across HTTP.
- Add exponential backoff with jitter, attempt limits, monotonic deadlines and
  `Retry-After` handling. Preserve event IDs across retries and honor category quotas.
- Aggregate Sentry client reports for queue overflow, rate limits, permanent network
  loss and shutdown drops without recursively reporting report-delivery failures.
- Acceptance: deterministic fake-clock tests for deadlines/retries, concurrent
  producers and flushers, exact loss accounting, slow/failed receiver tests, bounded
  shutdown under connection failures, and repeated native stress runs.
- No disk persistence in this milestone; document process-crash loss explicitly.

## v0.3 — Useful

- Retain minimal payloads by default. Add explicit field-level privacy policies,
  with the same final filtering applied before queueing and synchronous delivery.
- Add a post-enrichment `before_send` hook and breadcrumb hook; define drop and
  hook-failure behavior without retaining unfiltered data in the delivery queue.
- Add scoped context with isolation across nested calls and concurrent tasks.
- Add fingerprint/grouping controls and structured exception chains. Preserve
  oldest-to-newest stack ordering and support source context only when opted in.
- Acceptance: canary-secret tests through every capture route, hook ordering tests,
  concurrent scope isolation, and hosted grouping/stack-trace read-back fixtures.

## v0.4 — Hardened

- Select an established TLS implementation through a replaceable transport boundary;
  retain certificate and hostname verification and avoid implementing cryptography.
- Test supported compiler/OS/architecture combinations and document the matrix.
- Exercise trusted, untrusted, expired and wrong-host certificates, proxy behavior,
  timeouts, disconnects, truncated responses, slow receivers and payload limits.
- Acceptance: reproducible stress results with queue/memory bounds, shutdown timing,
  no deadlocks, and transport behavior verified using standard TLS tooling.
- Do not remove the production warning on the strength of a loopback test alone.

## v0.5 — Observability

- Emit Sentry structured-log envelopes with typed attributes, severity, timestamps,
  batching, bounded queues, log-category quotas and trace correlation.
- Add spans/transactions with context propagation, explicit sampling and lifecycle
  rules that remain consistent across Blood tasks and services.
- Instrument HTTP client/server boundaries with route/status/duration and sanitized
  attributes; exclude SDK ingestion calls to avoid recursive instrumentation.
- Acceptance: hosted logs/spans/trace continuity, sampling and privacy tests, and
  measured overhead for disabled, sampled-out and active instrumentation.
- Split into separate log, tracing and HTTP PRs; reuse delivery and privacy contracts
  established in v0.2/v0.3 rather than adding independent queues and policies.
