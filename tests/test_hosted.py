"""Offline regression tests for hosted read-back polling and error handling."""
import os
import subprocess
import unittest
from unittest.mock import patch

import hosted


class ReadBack(unittest.TestCase):
    @patch.dict(os.environ, {}, clear=True)
    def test_cli_event_processing_lag_is_retryable(self):
        # sentry api emits JSON on stdout without a numeric HTTP status.
        reply = subprocess.CompletedProcess([], 1, '{"detail":"Event not found"}', '')
        with patch("hosted.subprocess.run", return_value=reply), self.assertRaises(hosted.NotReady):
            hosted.api("projects/org/qa/events/abc/")

    @patch.dict(os.environ, {}, clear=True)
    def test_cli_auth_failure_does_not_poll_or_echo_diagnostics(self):
        reply = subprocess.CompletedProcess([], 10, '', 'sensitive diagnostic')
        with patch("hosted.subprocess.run", return_value=reply):
            with self.assertRaisesRegex(RuntimeError, "check login") as caught:
                hosted.api("projects/org/qa/events/abc/")
        self.assertNotIn("sensitive", str(caught.exception))

    @patch.dict(os.environ, {}, clear=True)
    def test_cli_success_reads_json(self):
        reply = subprocess.CompletedProcess([], 0, '{"eventID":"abc"}', '')
        with patch("hosted.subprocess.run", return_value=reply):
            self.assertEqual(hosted.api("projects/org/qa/events/abc/"), {"eventID": "abc"})


if __name__ == "__main__":
    unittest.main()
