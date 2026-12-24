"""Run from the workspace root with python3 tests/loopback.py. No Sentry account needed."""

import json
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.events.append((self.path, self.headers, body))
        self.send_response(self.server.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *_):
        pass


class Loopback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.clinic = Path(folder.name) / "clinic"
        cls.wrapper = Path(folder.name) / "tourniquet"
        for program in (cls.clinic, cls.wrapper):
            subprocess.run(["blood", "build", program.name + ".main", "--symbols",
                            "-o", program], check=True)
        cls.server = HTTPServer(("127.0.0.1", 0), Receiver)
        cls.addClassCleanup(cls.server.server_close)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.shutdown)
        cls.dsn = f"http://key:discarded@127.0.0.1:{cls.server.server_port}/base/42"

    def setUp(self):
        self.server.events = []
        self.server.status = 200

    def invoke(self, *args, **overrides):
        env = dict(os.environ, SENTRY_DSN=self.dsn, SENTRY_RELEASE="qa@1",
                   SENTRY_ENVIRONMENT="local", SENTRY_DEBUG="1")
        env.update(overrides)
        return subprocess.run(args, env=env, input=b"stdin\n", capture_output=True, timeout=12)

    def event(self):
        self.assertEqual(len(self.server.events), 1)
        path, headers, body = self.server.events[0]
        self.assertEqual(path, "/base/api/42/envelope/")
        self.assertEqual(len(headers.get_all("User-Agent")), 1)
        self.assertEqual(headers["Content-Type"], "application/x-sentry-envelope")
        self.assertNotIn("discarded", str(headers))
        head, item, payload, end = body.split(b"\n")
        self.assertEqual(end, b"")
        self.assertEqual(json.loads(item), {"type": "event", "length": len(payload)})
        event = json.loads(payload)
        sdk = event["sdk"]
        self.assertEqual(headers["X-Sentry-Auth"],
                         f"Sentry sentry_version=7, sentry_client={sdk['name']}/{sdk['version']}, sentry_key=key")
        self.assertEqual(json.loads(head)["event_id"], event["event_id"])
        self.assertRegex(event["event_id"], "^[0-9a-f]{32}$")
        self.assertEqual(event["environment"], "local")
        self.assertEqual(event["release"], "qa@1")
        return event

    def test_caught_error(self):
        child = self.invoke(self.clinic)
        self.assertEqual(child.returncode, 0, child.stderr)
        event = self.event()
        self.assertIn(event["event_id"].encode(), child.stdout)
        self.assertEqual(event["breadcrumbs"]["values"][0]["data"], {"liters": "5"})
        self.assertEqual(event["exception"]["values"][0]["type"], "Hemorrhage")

    def test_trap(self):
        child = self.invoke(self.wrapper, self.clinic, "trap")
        self.assertEqual(child.returncode, 101, child.stderr)
        event = self.event()
        self.assertIn(event["event_id"].encode(), child.stderr)
        self.assertEqual(event["level"], "fatal")
        error = event["exception"]["values"][0]
        self.assertFalse(error["mechanism"]["handled"])
        self.assertEqual(error["type"], "bounds_check")
        self.assertEqual(error["stacktrace"]["frames"][-1]["function"], "clinic.vein")

    def test_uncaught_failure(self):
        child = self.invoke(self.wrapper, "env", "SENTRY_DSN=bad", self.clinic)
        self.assertEqual(child.returncode, 1, child.stderr)
        error = self.event()["exception"]["values"][0]
        self.assertEqual(error["type"], "UncaughtFailure")
        self.assertIn("missing scheme", error["value"])

    def test_disabled_and_misconfigured(self):
        for dsn in ("", "bad"):
            child = self.invoke(self.wrapper, "sh", "-c", "cat; echo diagnostic >&2; exit 17",
                                SENTRY_DSN=dsn)
            self.assertEqual(child.returncode, 17)
            self.assertEqual(child.stdout, b"stdin\n")
            self.assertIn(b"diagnostic", child.stderr)
        self.assertEqual(self.server.events, [])

    def test_non_crash_exits(self):
        clean = self.invoke(self.wrapper, "sh", "-c", "echo 'blood failure: ignored' >&2")
        self.assertEqual(clean.returncode, 0)
        signal = self.invoke(self.wrapper, "sh", "-c", "kill -TERM $$")
        self.assertEqual(signal.returncode, 143)
        self.assertEqual(self.server.events, [])

    def test_rejected(self):
        self.server.status = 403
        child = self.invoke(self.clinic)
        self.assertEqual(child.returncode, 0)
        self.assertIn(b"not sent", child.stdout)
        self.assertIn(b"403", child.stderr)
        self.event()


if __name__ == "__main__":
    unittest.main()
