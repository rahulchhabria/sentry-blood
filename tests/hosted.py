"""Send four synthetic events to an explicit QA project and verify processed events.

Uses an existing `sentry` CLI login, or SENTRY_AUTH_TOKEN (project/event read).
Never prints the DSN, token, or raw events. No credentials are written to disk.
"""
import argparse
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from protocol import PACKAGE_VERSION


class NotReady(Exception):
    pass


def api(path):
    token = os.environ.get("SENTRY_AUTH_TOKEN")
    if token:
        base = os.environ.get("SENTRY_URL", "https://sentry.io").rstrip("/")
        if urllib.parse.urlsplit(base).scheme != "https":
            raise RuntimeError("SENTRY_URL must use HTTPS")
        req = urllib.request.Request(base + "/api/0/" + path,
                                     headers={"Authorization": "Bearer " + token})
        try:
            with urllib.request.urlopen(req, timeout=15) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code in {404, 429, 500, 502, 503, 504}:
                raise NotReady from None
            raise RuntimeError(f"Sentry read-back failed (HTTP {error.code})") from None
    result = subprocess.run(["sentry", "api", path, "--json"],
                            capture_output=True, text=True, timeout=20)
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict) and payload.get("detail") == "Event not found":
        raise NotReady
    if result.returncode:
        # Retry only ingestion lag or transient API errors; don't echo CLI diagnostics.
        if re.search(r"\b(404|429|500|502|503|504)\b", result.stderr):
            raise NotReady
        raise RuntimeError("Sentry CLI read-back failed; check login and project/event read access")
    if payload is None:
        raise RuntimeError("Sentry CLI returned an invalid API response")
    return payload


def verify(event, event_id, release, kind, details):
    assert event["eventID"] == event_id, "read-back event ID mismatch"
    assert event["platform"] == "other"
    assert event["sdk"]["name"] == "sentry.blood"
    assert event["sdk"]["version"] == PACKAGE_VERSION
    assert event["release"]["version"] == release
    tags = {tag["key"]: tag["value"] for tag in event.get("tags", [])}
    assert tags["environment"] == "sdk-verification"
    assert not event.get("errors"), "Sentry reported payload processing errors"
    entries = {entry["type"]: entry["data"] for entry in event["entries"]}
    if kind == "message":
        assert tags["level"] == "warning"
        assert entries["message"]["formatted"] == "line one\nline two: 🩸 café"
    else:
        exception = entries["exception"]["values"][0]
        assert exception["type"] == ("bounds_check" if kind == "trap" else "Hemorrhage")
        assert exception["mechanism"]["handled"] is (kind != "trap")
        assert tags["level"] == ("fatal" if kind == "trap" else "error")
        if not details:
            assert exception["value"] == "[Filtered]"
            assert not exception.get("stacktrace")
            assert not entries.get("breadcrumbs", {}).get("values")
        else:
            assert exception["value"] != "[Filtered]"
            assert entries["breadcrumbs"]["values"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()
    if not all(re.fullmatch(r"[a-zA-Z0-9_-]+", x) for x in (args.org, args.project)):
        parser.error("org/project must be slugs")
    if not 1 <= args.timeout <= 300:
        parser.error("timeout must be between 1 and 300 seconds")
    prefix = f"projects/{args.org}/{args.project}/"
    project = api(prefix)
    dsn = os.environ.get("SENTRY_DSN")
    if not dsn:
        keys = api(prefix + "keys/")
        dsn = next(key["dsn"]["public"] for key in keys if key["isActive"])
    target = urllib.parse.urlsplit(dsn)
    if target.scheme != "https" or target.path.rsplit("/", 1)[-1] != str(project["id"]):
        raise RuntimeError("DSN must use HTTPS and belong to the selected QA project")
    release = "sentry-blood-verification@" + str(time.time_ns())
    env = dict(os.environ, SENTRY_DSN=dsn, SENTRY_ALLOW_HTTP="0",
               SENTRY_ENVIRONMENT="sdk-verification", SENTRY_RELEASE=release,
               SENTRY_SEND_DETAILS="0", SENTRY_DEBUG="0")
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as folder:
        binaries = {name: str(Path(folder) / name) for name in ("clinic", "tourniquet")}
        for name, binary in binaries.items():
            subprocess.run(["blood", "build", name + ".main", "--symbols", "-o", binary],
                           cwd=root, check=True, timeout=300)
        for kind, details in (("error", False), ("trap", False), ("error", True), ("message", True)):
            command = [binaries["clinic"]]
            if kind == "trap":
                command = [binaries["tourniquet"], binaries["clinic"], "trap"]
            elif kind == "message":
                command.append("message")
            child = subprocess.run(command, env=dict(env, SENTRY_SEND_DETAILS=str(int(details))),
                                   capture_output=True, text=True, timeout=20)
            assert child.returncode == (101 if kind == "trap" else 0), "fixture exit mismatch"
            match = re.search(r"(?:event: |applied\. event )([0-9a-f]{32})", child.stdout + child.stderr)
            assert match, "fixture did not receive an ingestion acknowledgement"
            event_id = match[1]
            deadline = time.monotonic() + args.timeout
            while True:
                try:
                    event = api(prefix + f"events/{event_id}/")
                    break
                except NotReady:
                    if time.monotonic() >= deadline:
                        raise RuntimeError(f"Processed event {event_id} did not appear before timeout") from None
                    time.sleep(2)
            verify(event, event_id, release, kind, details)
            print(f"verified {kind} details={details}: {event_id}", flush=True)


if __name__ == "__main__":
    main()
