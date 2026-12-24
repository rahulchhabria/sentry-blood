# Sentry for Blood

Error reporting for Blood. A tourniquet for crashes.

An unofficial, experimental Sentry SDK for [Blood](https://blood-lang.org). Capture caught errors, report `std.Log.error` calls, and wrap a program with `tourniquet` to report fatal traps. The joke is the name. The events are real.

This is a community side project, not an official Sentry integration or supported by Sentry.

> [!WARNING]
> Blood is pre-alpha, and its TLS is unaudited. So is this. Don't use it in production.

Tested with **Blood 0.0.20 on Ubuntu 24.04 x86_64, using Clang 18** in CI. Other platforms are unverified. See the [verification results](VERIFICATION.md).

## Send your first event

Use a test project in Sentry (choose **Other** if creating one). Copy its DSN from **Project Settings → Client Keys (DSN)** ([Sentry's DSN guide](https://docs.sentry.io/concepts/key-terms/dsn-explainer/)). You only need the project DSN to send events; no API auth token is required.

In **Bash on Ubuntu 24.04 x86_64**:

```bash
sudo apt-get update
sudo apt-get install -y git curl ca-certificates clang-18 build-essential
git clone --branch v0.1.0 --depth 1 https://github.com/rahulchhabria/sentry-blood.git
cd sentry-blood
bash scripts/install-blood.sh
export PATH="$PWD/.blood/toolchain:$PATH"
export BLOOD_CC=clang-18
blood pkg fetch
```

Paste the DSN at the prompt; it is hidden while you type and stays out of shell history:

```bash
read -r -s -p "Paste your Sentry project DSN: " SENTRY_DSN
printf '\n'
export SENTRY_DSN
export SENTRY_ENVIRONMENT=blood-playground
export SENTRY_RELEASE=sentry-blood-demo@0.1.0
export SENTRY_SEND_DETAILS=0
blood run clinic.main
```

The clinic catches a synthetic `Hemorrhage` and prints `event: <32-character ID>` followed by `drew 0 liters`. Open **Issues** in your Sentry project, select the `blood-playground` environment, and look for **Hemorrhage: [Filtered]**. Allow a little time for processing. The printed ID acknowledges delivery; seeing the processed event in Sentry confirms ingestion.

If it prints `event: not sent`, check the DSN and rerun with `SENTRY_DEBUG=1 blood run clinic.main`. No DSN means sending is disabled. The filtered message is intentional: [privacy defaults](#privacy-defaults) omit application details.

For a fatal crash, keep the same shell and run:

```bash
mkdir -p .blood/bin
blood build clinic.main --symbols -o .blood/bin/clinic
blood build tourniquet.main --symbols -o .blood/bin/tourniquet
.blood/bin/tourniquet .blood/bin/clinic trap
```

This deliberately exits with status **101**. The wrapper prints `tourniquet: applied. event <ID>` and sends a fatal `bounds_check` event to the same project.

## Capture an error

```blood
pub fn main() fails { sentry.BadDsn } {
    provide { std.sys.Host, http.DnsLookup } {
        let options = sentry.Options.from_env()
        options.allowed_error_types = ["Hemorrhage"]
        let transport = options.transport()
        provide { http.ClientFetch(transport), sentry.Client.Live(move options) } {
            let _ = sentry.Client.capture_error("Hemorrhage", "5 liters")
        }
    }
}
```

`from_env` reads `SENTRY_DSN`, `SENTRY_RELEASE` and `SENTRY_ENVIRONMENT`. With no DSN, nothing is sent. `SENTRY_DEBUG=1` prints why an event was dropped.

Libraries can declare `needs { sentry.Client }`. The default `sentry.Client.Null` does nothing.

## Privacy defaults

**Upgrading from the original client changes what you send.** `Client.Live` builds a minimal event before delivery or buffering. It generates a fresh ID and timestamp, sends severity, SDK and runtime metadata, and includes the configured release and environment. Use non-sensitive deployment labels.

- Messages and exception values become `[Filtered]`. The first exception keeps its handled flag and a fixed mechanism. Unknown types become `BloodError`. To keep distinct issues, put static, non-sensitive names in `allowed_error_types` as above. Known runtime names such as `bounds_check` and `UncaughtFailure` are built in.
- The client omits stack frames, paths, logger names, users, tags, extra fields and breadcrumbs. It ignores caller-supplied IDs, timestamps, release and environment overrides.
- **`SENTRY_SEND_DETAILS=1` or `options.send_details = true` opts into the full original payload.** This can expose tokens, user information, source paths, log fields and arbitrary crash text. There is no automatic secret detection in that mode.
- Filtering happens in `Client.Live`. Direct calls to `parse_crash` and `envelope`, other logging layers, and local stderr still contain original data.
- HTTPS is required by default. For a trusted local test receiver, explicitly set `SENTRY_ALLOW_HTTP=1` or `options.allow_http = true`. Use a dedicated transport because it permits private addresses.

## Delivery and retries

By default, capture waits for HTTP 2xx before returning an ID. Sentry can still discard the event during processing. During an error or global quota the client drops synchronous captures.

For deferred delivery set `options.queue_capacity = 32` before providing `Client.Live`. Capture then returns an ID when queued, or `.None` if full or disabled. Call these inside the same layer on a worker or at a convenient point before shutdown.

```blood
let delivered = sentry.Outbox.flush()
let remaining = sentry.Outbox.pending()
```

A flush performs synchronous network I/O. It stops on a transient failure and retains that event for up to two further attempts with the same ID. Schedule subsequent flushes with a delay. The client respects Sentry quotas and numeric `Retry-After` on 429 and 503. Permanent failures are discarded. Capacity counts events, including any in flight. Pending events live only in memory and are lost when the layer exits or the process crashes.

## Capture logs

Add `sentry.Log` above your `std.Log` layer. `std.Log.error` sends an event, `info` and `warn` leave breadcrumbs in full-detail mode, and every record still reaches the layer below.

```blood
provide { http.ClientFetch(transport), sentry.Client.Live(move options), std.Log.Null, sentry.Log } {
    std.Log.info("needle in", [.Uint("gauge", 21)])
    std.Log.error("vein not found")
}
```

## Capture crashes

A Blood trap ends the process on the spot, so nothing inside it can report the crash. Clone this repo, build the tourniquet, and apply it from outside:

```sh
mkdir -p .blood/bin
blood build tourniquet.main -o .blood/bin/tourniquet
.blood/bin/tourniquet ./your-program --its-args
```

```text
blood trap: bounds_check in clinic:clinic.vein at examples/clinic/main.blood:14: index 7 out of bounds for len 2
tourniquet: applied. event 5b4079fe920c4f64b6f21e55e05bfb73
```

It passes stdin, stdout, stderr and the exit status through. Traps and uncaught failures become fatal events. An invalid wrapper DSN produces a warning and leaves the child's exit status intact. The wrapper recognizes crash markers and consecutive backtrace frames in stderr. Treat crash text as sensitive. Failure values can contain application data, and a program can print its own crash markers. In full-detail mode, build your program with `--symbols` or `--dev` to get function names in the stack trace.

## Filter events

There is no `before_send`. Write a layer, and provide it after `sentry.Client.Live`:

```blood
layer Bandage: sentry.Client needs { sentry.Client } {
    /// Papercuts don't need a doctor.
    fn capture_event(event: sentry.Event) -> Option<str> {
        if event.level == .Debug { return .None }
        sentry.Client.capture_event(event)
    }
    /// Never send who it was.
    fn set_user(user: Option<sentry.User>) {}
    ..
}
```

`capture_event` sees the event before tags, breadcrumbs and the user are added, so filter those in `set_tag`, `add_breadcrumb` and `set_user`.

## Current limits

- The client requests a 2-second connection timeout and a 5-second total timeout.
- Deferred delivery needs explicit flushing; there is no background worker, automatic shutdown flush or persistence.
- No tracing, sessions, sampling or source context.
- `capture_error` takes the type name as text, and has no stack trace.

## Development and verification

After installing the pinned toolchain and adding it to `PATH` as above:

```sh
blood pkg fetch
blood check
blood test
blood test --guard sentry_tests.blood
blood test --fuzz 1000 property_tests.blood
python3 tests/loopback.py
```

The loopback tests build both programs and use a temporary HTTP receiver on `127.0.0.1`. They need Python 3 and a POSIX shell. The HTTPS test also needs Linux, bubblewrap and OpenSSL. It mounts a temporary CA only for the test child and checks rejection without it. The tests override `SENTRY_DSN` and do not contact Sentry.

On GitHub's Ubuntu runner, `TLS_FIXTURE_SUDO=1` uses passwordless sudo only to
create the TLS fixture's mount namespace. The binary runs with the runner's UID/GID
in private user/PID namespaces with all capabilities dropped. It changes neither host trust nor security
settings. Local tests use unprivileged bubblewrap by default.

CI runs these checks on Ubuntu 24.04 x86_64 with Blood 0.0.20 and Clang 18.
Blood requires Clang 16+; set `BLOOD_CC` when your default Clang is older.
`bash scripts/install-blood.sh`
installs the checksum-pinned compiler under `.blood/toolchain`; add that directory
to `PATH`. `REQUIRE_TLS_TESTS=1` makes missing TLS test dependencies a failure in CI.
The independent protocol checks cover envelope framing, UTF-8 lengths, IDs,
timestamps and authentication. Full-detail captures replace malformed event IDs;
valid lowercase 32-character hexadecimal IDs are preserved.

### Hosted ingestion

Use a dedicated QA project. The smoke test sends four synthetic events (minimal
caught error, minimal crash, full-detail caught error and Unicode message), then
polls the Sentry API for their processed payloads. It checks IDs, release,
environment, exception handling, privacy, message content and processing errors.
It fails if events never arrive even when ingestion returned 2xx.

```sh
python3 tests/hosted.py --org YOUR_ORG --project YOUR_QA_PROJECT
```

Locally it uses your existing `sentry` CLI login and retrieves the selected
project's public DSN without printing it. Alternatively provide `SENTRY_DSN` and a
`SENTRY_AUTH_TOKEN` with project/event read access. Never commit either value.

The manual **Hosted ingestion** GitHub Actions workflow uses the `sentry-qa`
environment. Configure its `SENTRY_DSN` and read-only `SENTRY_AUTH_TOKEN` secrets
before dispatching it with the QA organization/project slugs. Hosted credentials
are never used in pull-request CI. The v0.1 [hosted verification run](https://github.com/rahulchhabria/sentry-blood/actions/runs/51503846599)
passed for all four processed events. Reruns need valid credentials of their own.

See [ROADMAP.md](ROADMAP.md) for milestones and acceptance criteria.
