"""Run from the workspace root with python3 tests/loopback.py. No Sentry account needed."""

import json
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from protocol import event_envelope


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
        if os.environ.get("REQUIRE_TLS_TESTS") == "1" and not (
                shutil.which("bwrap") and shutil.which("openssl")):
            raise RuntimeError("Required TLS fixture needs bubblewrap and OpenSSL")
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

    def invoke(self, *args, stdin=b"stdin\n", **overrides):
        env = dict(os.environ, SENTRY_DSN=self.dsn, SENTRY_RELEASE="qa@1",
                   SENTRY_ENVIRONMENT="local", SENTRY_DEBUG="1",
                   SENTRY_ALLOW_HTTP="1", SENTRY_SEND_DETAILS="0")
        env.update(overrides)
        return subprocess.run(args, env=env, input=stdin, capture_output=True, timeout=12)

    def event(self):
        self.assertEqual(len(self.server.events), 1)
        path, headers, body = self.server.events[0]
        event_envelope(body)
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

    def test_unicode_message_framing(self):
        child = self.invoke(self.clinic, "message", SENTRY_SEND_DETAILS="1")
        self.assertEqual(child.returncode, 0, child.stderr)
        event = self.event()
        self.assertEqual(event["message"]["formatted"], "line one\nline two: 🩸 café")
        self.assertEqual(event["level"], "warning")
        body = self.server.events[0][2]
        header, item, payload, _ = body.split(b"\n")
        with self.assertRaises(AssertionError):
            event_envelope(body[:-2] + b"\n")
        bad_item = dict(json.loads(item), length=len(payload) - 1)
        with self.assertRaises(AssertionError):
            event_envelope(header + b"\n" + json.dumps(bad_item).encode() + b"\n" + payload + b"\n")

    def test_caught_error(self):
        child = self.invoke(self.clinic, SENTRY_SEND_DETAILS="1")
        self.assertEqual(child.returncode, 0, child.stderr)
        event = self.event()
        self.assertIn(event["event_id"].encode(), child.stdout)
        self.assertEqual(event["breadcrumbs"]["values"][0]["data"], {"liters": "5"})
        self.assertEqual(event["exception"]["values"][0]["type"], "Hemorrhage")

    def test_minimal_error(self):
        child = self.invoke(self.clinic)
        self.assertEqual(child.returncode, 0, child.stderr)
        event = self.event()
        self.assertNotIn("breadcrumbs", event)
        self.assertNotIn("tags", event)
        error = event["exception"]["values"][0]
        self.assertEqual(error["type"], "Hemorrhage")
        self.assertEqual(error["value"], "[Filtered]")

    def test_trap(self):
        child = self.invoke(self.wrapper, self.clinic, "trap")
        self.assertEqual(child.returncode, 101, child.stderr)
        event = self.event()
        self.assertIn(event["event_id"].encode(), child.stderr)
        self.assertEqual(event["level"], "fatal")
        error = event["exception"]["values"][0]
        self.assertFalse(error["mechanism"]["handled"])
        self.assertEqual(error["type"], "bounds_check")
        self.assertNotIn("stacktrace", error)
        self.assertEqual(error["value"], "[Filtered]")

    def test_uncaught_failure(self):
        child = self.invoke(self.wrapper, "env", "SENTRY_DSN=bad", self.clinic)
        self.assertEqual(child.returncode, 1, child.stderr)
        error = self.event()["exception"]["values"][0]
        self.assertEqual(error["type"], "UncaughtFailure")
        self.assertEqual(error["value"], "[Filtered]")

    def test_forged_trap(self):
        trap = ("blood trap: secret in secret:secret at /secret/secret.blood:3: token=secret\n"
                "backtrace:\n  #0 secret (0x1234)\n")
        child = self.invoke(self.wrapper, "sh", "-c", "cat >&2; exit 1",
                            SENTRY_SEND_DETAILS="true", stdin=trap.encode())
        self.assertIn(b"token=secret", child.stderr)
        self.assertEqual(self.event()["exception"]["values"][0]["type"], "BloodError")
        self.assertNotIn(b"secret", self.server.events[0][2])

    def test_cleartext_requires_opt_in(self):
        child = self.invoke(self.clinic, SENTRY_ALLOW_HTTP="0")
        self.assertNotEqual(child.returncode, 0)
        self.assertEqual(self.server.events, [])

    @unittest.skipUnless(shutil.which("bwrap") and shutil.which("openssl"),
                         "TLS fixture needs Linux bubblewrap and OpenSSL")
    def test_https(self):
        # Mount a throwaway CA only inside the child. Never modify the host trust store.
        with tempfile.TemporaryDirectory() as folder:
            def openssl(*args):
                subprocess.run(["openssl", *args], cwd=folder, check=True, capture_output=True)

            openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", "/CN=QA Root", "-keyout", "ca.key", "-out", "ca.pem",
                    "-addext", "basicConstraints=critical,CA:TRUE")
            openssl("req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost",
                    "-keyout", "server.key", "-out", "server.csr")
            root = Path(folder)
            (root / "ext").write_text("subjectAltName=DNS:localhost,IP:127.0.0.1\n"
                                      "extendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE\n")
            openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey",
                    "ca.key", "-CAcreateserial", "-out", "server.pem", "-days", "1",
                    "-extfile", "ext")
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(root / "server.pem", root / "server.key")
            with HTTPServer(("127.0.0.1", 0), Receiver) as server:
                server.socket = ctx.wrap_socket(server.socket, server_side=True)
                server.status = 200
                server.events = self.server.events
                threading.Thread(target=server.serve_forever, daemon=True).start()
                dsn = f"https://key@localhost:{server.server_port}/base/42"
                try:
                    rejected = self.invoke(self.clinic, SENTRY_DSN=dsn, SENTRY_ALLOW_HTTP="0")
                    self.assertIn(b"not sent", rejected.stdout)
                    self.assertEqual(server.events, [])
                    sandbox = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev",
                               "--proc", "/proc", "--ro-bind", root / "ca.pem",
                               "/etc/ssl/certs/ca-certificates.crt", "--"]
                    if os.environ.get("TLS_FIXTURE_SUDO") == "1":
                        # Ubuntu hosted runners deny unprivileged UID mapping. Elevate
                        # namespace setup only; execute with no capabilities under
                        # the runner's UID/GID in private user and PID namespaces.
                        # These directories contain only synthetic fixtures. Public
                        # CA/binaries must be readable after namespace UID mapping;
                        # OpenSSL's private key files keep their original 0600 mode.
                        root.chmod(0o755)
                        self.clinic.parent.chmod(0o755)
                        keep = ("SENTRY_DSN,SENTRY_RELEASE,SENTRY_ENVIRONMENT,SENTRY_DEBUG,"
                                "SENTRY_ALLOW_HTTP,SENTRY_SEND_DETAILS")
                        sandbox = ["sudo", "-n", "--preserve-env=" + keep,
                                   sandbox[0], "--unshare-user", "--unshare-pid",
                                   "--uid", str(os.getuid()), "--gid", str(os.getgid()),
                                   "--cap-drop", "ALL", "--die-with-parent", *sandbox[1:]]
                    accepted = self.invoke(*sandbox, self.clinic,
                                           SENTRY_DSN=dsn, SENTRY_ALLOW_HTTP="0")
                    self.assertEqual(accepted.returncode, 0, accepted.stderr.decode(errors="replace"))
                    self.assertNotIn(b"not sent", accepted.stdout,
                                     accepted.stderr.decode(errors="replace"))
                    self.assertIn(self.event()["event_id"].encode(), accepted.stdout)
                finally:
                    server.shutdown()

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
