"""Independent checks against Sentry's documented event-envelope wire format.

https://develop.sentry.dev/sdk/foundations/envelopes/
https://develop.sentry.dev/sdk/foundations/envelopes/event-payloads/
"""
import datetime
import json
import re
from pathlib import Path

PACKAGE_VERSION = re.search(r'version:\s*"([^"]+)"',
                            (Path(__file__).resolve().parents[1] / "package.blood").read_text())[1]


def timestamp(value):
    parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None, "timestamp must include an offset"


def event_envelope(body):
    header_line, item_line, rest = body.split(b"\n", 2)
    header, item = json.loads(header_line), json.loads(item_line)
    assert item["type"] == "event"
    length = item["length"]
    assert type(length) is int and length > 0
    assert len(rest) == length + 1 and rest[length:] == b"\n", "invalid byte length/framing"
    event = json.loads(rest[:length])
    assert re.fullmatch(r"[0-9a-f]{32}", event["event_id"])
    assert header["event_id"] == event["event_id"]
    timestamp(header["sent_at"])
    timestamp(event["timestamp"])
    assert event["platform"] == "other"
    assert event["level"] in {"debug", "info", "warning", "error", "fatal"}
    assert header["sdk"] == event["sdk"]
    assert event["sdk"]["name"] == "sentry.blood"
    assert event["sdk"]["version"] == PACKAGE_VERSION
    assert "message" in event or "exception" in event
    return event
