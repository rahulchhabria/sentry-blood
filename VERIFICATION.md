# v0.1 verification

Verified on 2026-12-24 using Blood 0.0.20 on Linux x86_64.
The GitHub runner uses Ubuntu 24.04 and explicit Clang 18; older Ubuntu 22.04
default Clang cannot compile this toolchain's LLVM syntax.

| Check | Result |
| --- | --- |
| `blood check` | Pass |
| `blood test` | 25 passed |
| `blood test --guard sentry_tests.blood` | 23 native guarded tests passed |
| `blood test --fuzz 1000 property_tests.blood` | Both properties passed, 2,000 candidates total |
| `REQUIRE_TLS_TESTS=1 python3 tests/loopback.py` | 11 passed, including trusted/untrusted HTTPS |
| `python3 -m unittest discover -s tests -p 'test_*.py'` | 3 offline runner regressions passed |
| `bash scripts/install-blood.sh` | Download checksum and compiler version verified |
| Hosted synthetic events | Caught error and crash in minimal mode; caught error and Unicode message in full-detail mode |

Hosted verification used a dedicated `sentry-blood-qa` project and the
`sdk-verification` environment. Each event was retrieved by its returned ID from
Sentry's processed-event API. The test checked SDK identity/version, release,
environment, exception type/handled state, redaction, breadcrumbs, Unicode text
and the absence of processing errors. It did not treat HTTP 2xx as proof of ingestion.

Remote results: the **Blood verification** check on
[PR #3](https://github.com/rahulchhabria/sentry-blood/pull/3/checks) and the successful
[Hosted ingestion run](https://github.com/rahulchhabria/sentry-blood/actions/runs/51503846599),
which verified all four processed events from GitHub Actions against merged main.
Main requires that GitHub Actions check on an up-to-date PR, resolved conversations,
and disallows force-pushes/deletion, with enforcement for administrators.

## Limits

- Rerunning the manual hosted Actions workflow needs a valid `SENTRY_DSN` and
  read-only `SENTRY_AUTH_TOKEN` in the `sentry-qa` GitHub environment. Sending
  events with the README quickstart needs only a DSN; API credentials are used
  by the verification runner to read processed events back.
- Local TLS interoperability checks are not a security audit. The production
  warning remains; this milestone does not replace Blood's TLS implementation.
- Deferred delivery still requires explicit flushing. Background workers,
  bounded shutdown and client reports are v0.2 work.
- These are synthetic payloads; they do not establish behavior under production
  load or across the platform matrix planned for v0.4.
