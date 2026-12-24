# Sentry for Blood

You run `blood test`. We handle the results.

An unofficial, mostly unserious Sentry SDK for [Blood](https://blood-lang.org). The joke is the name. The events are real.

> [!WARNING]
> Blood is pre-alpha, and its TLS is unaudited. So is this. Don't use it in production.

## Capture an error

```blood
pub fn main() fails { sentry.BadDsn } {
    provide { std.sys.Host, http.DnsLookup } {
        let options = sentry.Options.from_env()
        let transport = options.transport()
        provide { http.ClientFetch(transport), sentry.Client.Live(move options) } {
            sentry.Client.set_tag("blood.type", "O-negative")
            let _ = sentry.Client.capture_error("Hemorrhage", "5 liters")
        }
    }
}
```

`from_env` reads `SENTRY_DSN`, `SENTRY_RELEASE` and `SENTRY_ENVIRONMENT`. With no DSN, nothing is sent. `SENTRY_DEBUG=1` prints why an event was dropped.

A returned event ID means the endpoint answered with HTTP 2xx. Sentry can still filter or discard the event during processing. The client drops events during a Sentry error or global quota and honors numeric `Retry-After` on HTTP 429. It does not queue or retry them.

Everything else only declares `needs { sentry.Client }`. Libraries can too: the default is `sentry.Client.Null`, which does nothing.

## Capture logs

Add `sentry.Log` above your `std.Log` layer. `std.Log.error` sends an event, `info` and `warn` leave breadcrumbs, and every record still reaches the layer below.

```blood
provide { http.ClientFetch(transport), sentry.Client.Live(move options), std.Log.Null, sentry.Log } {
    std.Log.info("needle in", [.Uint("gauge", 21)])
    std.Log.error("vein not found")
}
```

## Capture crashes

A Blood trap ends the process on the spot, so nothing inside it can report the crash. Clone this repo, build the tourniquet, and apply it from outside:

```sh
blood build tourniquet.main -o /usr/local/bin/tourniquet
SENTRY_DSN=... tourniquet ./your-program --its-args
```

```text
blood trap: bounds_check in clinic:clinic.vein at examples/clinic/main.blood:14: index 7 out of bounds for len 2
tourniquet: applied. event 5b4079fe920c4f64b6f21e55e05bfb73
```

It passes stdin, stdout, stderr and the exit status through. Traps and uncaught failures become fatal events. An invalid wrapper DSN produces a warning and leaves the child's exit status intact. The wrapper recognizes crash markers and consecutive backtrace frames in stderr. Treat crash text as sensitive. Failure values can contain application data, and a program can print its own crash markers. Build your program with `--symbols` or `--dev` to get function names in the stack trace.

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

## Not here yet

- Capture waits for the HTTP request to finish. The client requests a 2-second connection timeout and a 5-second total timeout.
- No tracing, sessions, sampling or source context.
- `capture_error` takes the type name as text, and has no stack trace.

## Try it

```sh
blood pkg fetch
blood check
blood test
python3 tests/loopback.py
```

The loopback tests build both programs and use a temporary HTTP receiver on `127.0.0.1`. They need Python 3 and a POSIX shell. They override `SENTRY_DSN` and do not contact Sentry.

To check hosted ingestion, point the example at a test project and look up the printed event ID in Sentry.

```sh
SENTRY_DSN=... SENTRY_DEBUG=1 blood run clinic.main
```
