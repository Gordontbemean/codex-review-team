"""Exercise the transport with a simulated CLI. Never launch a real executable."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from review_team.antigravity import Antigravity, DEFAULT_MODELS, ReviewError, _find


class TransportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.exe = Path(tmp.name) / "agy.exe"
        self.exe.touch()
        self.client = Antigravity(self.exe)
        self.model = DEFAULT_MODELS["claude"]
        self.answer = {"token": "review-id", "decision": "PASS", "facts": [1]}
        self.output = {"status": "SUCCESS", "response": json.dumps(self.answer),
                       "structured_output": self.answer}
        reset = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        self.buckets = [{"id": f"3p-{window}", "remaining_fraction": 0.8, "reset_time": reset}
                        for window in ("5h", "weekly")]
        self.usage = {"status": "SUCCESS", "command": {"data": {"groups": [
            {"buckets": self.buckets}]}}}
        self.commands = []
        self.fail = None
        self.inspect = None
        self.run = self.enterContext(patch("subprocess.run", side_effect=self.fake_cli))

    def fake_cli(self, args, **options):
        self.assertEqual(args[0], str(self.exe.resolve()))
        self.commands.append(args[1])
        if self.fail == args[1]:
            return subprocess.CompletedProcess(args, 1, "PRIVATE", "PRIVATE")
        if args[1] == "--no-server":
            if self.inspect:
                self.inspect(args, options)
            return subprocess.CompletedProcess(args, 0, json.dumps(self.output), "")
        stdout = {"login": "", "models": self.model + " selected", "usage": json.dumps(self.usage)}
        return subprocess.CompletedProcess(args, 0, stdout[args[1]], "")

    def review(self):
        return self.client.review("claude", self.model, "PRIVATE", {"type": "object"},
                                  {"image1.png": b"pixels"})

    def test_path_discovery(self):
        with patch.dict(os.environ, {"PATH": os.pathsep.join(["", ".", str(self.exe.parent)])}):
            self.assertEqual(_find(None), str(self.exe.resolve()))
            with patch.object(Path, "cwd", return_value=self.exe.parent):
                with self.assertRaises(ReviewError):
                    _find(None)
        for invalid in ("agy.exe", str(self.exe.with_suffix(".cmd"))):
            with self.assertRaises(ReviewError):
                _find(invalid)

    def test_review_uses_only_staged_copies_and_rechecks_quota(self):
        def inspect(args, options):
            wd = options["cwd"]
            self.assertNotIn("PRIVATE", str(args))
            self.assertNotIn("GOOGLE_API_KEY", options["env"])
            self.assertFalse(options["shell"])
            self.assertEqual(options["stdin"], subprocess.DEVNULL)
            self.assertEqual(options["creationflags"], getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.assertEqual((wd / "packet.txt").read_text(), "PRIVATE")
            self.assertEqual((wd / "image1.png").read_bytes(), b"pixels")
            self.assertEqual(args[args.index("--model") + 1], self.model)
            self.assertIn("--disable-slash-commands", args)
            spec = Path(args[args.index("--json-schema") + 1])
            self.assertEqual(json.loads(spec.read_text()), {"type": "object"})
            settings = json.loads(Path(args[args.index("--settings") + 1]).read_text())
            self.assertIs(settings["useG1Credits"], False)
            self.assertIs(settings["allowNonWorkspaceAccess"], False)
            for tool in ("command", "mcp", "write_file", "search_web", "browser", "read_url", "execute_url"):
                self.assertIn(f"{tool}(*)", settings["permissions"]["deny"])

        self.inspect = inspect
        self.assertTrue(self.client.availability("claude", self.model)[0])
        with patch.dict(os.environ, {"GOOGLE_API_KEY": "PRIVATE"}):
            self.assertEqual(self.review(), self.answer)
        self.assertEqual(self.commands, ["login", "models", "usage"] * 2 + ["--no-server"])
        self.assertFalse(self.run.call_args.kwargs["cwd"].exists())
        self.assertEqual(self.client.requested_model, self.model)
        self.assertIsNone(self.client.reported_model)

    def test_invalid_request_stops_before_cli(self):
        for key in ("../image1.jpg", "image1.gif", "image2.jpg:payload", "sub/image1.png"):
            with self.assertRaises(ReviewError):
                self.client.review("claude", self.model, "task", {}, {key: b""})
        self.assertFalse(self.client.availability("gemini", self.model)[0])
        self.run.assert_not_called()

    def test_gemini_uses_its_own_pool(self):
        self.model = DEFAULT_MODELS["gemini"]
        self.assertFalse(self.client.availability("gemini", self.model)[0])
        for b in self.buckets:
            b["id"] = b["id"].replace("3p-", "gemini-")
        self.assertTrue(self.client.availability("gemini", self.model)[0])

    def test_low_allowance_in_either_window_blocks_review(self):
        for bucket in self.buckets:
            bucket["remaining_fraction"] = 0.10
            with self.assertRaises(ReviewError) as failure:
                self.review()
            self.assertGreater(failure.exception.retry_after, 60)
            bucket["remaining_fraction"] = 0.80
        self.assertNotIn("--no-server", self.commands)

    def test_availability_is_never_cached(self):
        self.assertTrue(self.client.availability("claude", self.model)[0])
        self.usage["status"] = "ERROR"
        with self.assertRaises(ReviewError):
            self.review()
        self.assertFalse(self.client.availability("claude", self.model + "-other")[0])
        self.assertNotIn("--no-server", self.commands)
        self.assertEqual(self.commands[-1], "models")

    def test_uncertain_usage_fails_closed(self):
        for field, value in (("disabled", True), ("remaining_fraction", True),
                             ("remaining_fraction", 1.1), ("reset_time", "2000-01-01T00:00:00Z"),
                             ("reset_time", "2099-01-01"), ("remaining_fraction", None)):
            with self.subTest(field=field, value=value), patch.dict(self.buckets[0], {field: value}):
                self.assertFalse(self.client.availability("claude", self.model)[0])
        self.buckets.append(self.buckets[1])
        self.assertFalse(self.client.availability("claude", self.model)[0])

    def test_only_full_five_hour_window_can_omit_reset(self):
        del self.buckets[0]["reset_time"]
        self.assertFalse(self.client.availability("claude", self.model)[0])
        self.buckets[0]["remaining_fraction"] = 1
        self.assertTrue(self.client.availability("claude", self.model)[0])
        self.buckets[1]["remaining_fraction"] = 1
        del self.buckets[1]["reset_time"]
        self.assertFalse(self.client.availability("claude", self.model)[0])

    def test_failures_are_redacted_without_retry(self):
        for self.fail in ("login", "models", "usage", "--no-server"):
            self.commands.clear()
            with self.assertRaises(ReviewError) as failure:
                self.review()
            self.assertFalse(failure.exception.received)
            self.assertNotIn("PRIVATE", str(failure.exception))
            self.assertEqual(self.commands.count(self.fail), 1)
            self.assertEqual(self.commands[-1], self.fail)

    def test_timeout_is_redacted(self):
        self.run.side_effect = subprocess.TimeoutExpired("PRIVATE", 1)
        with self.assertRaises(ReviewError) as failure:
            self.review()
        self.assertGreaterEqual(failure.exception.retry_after, 60)
        self.assertNotIn("PRIVATE", str(failure.exception))

    def test_malformed_answers_are_distinct_from_transport_failures(self):
        for fields in ({"response": "PRIVATE"}, {"structured_output": {}},
                       {"response": '{"token":"x","token":"y"}', "structured_output": {"token": "y"}},
                       {"response": '{"token":"x","v":1}', "structured_output": {"token": "x", "v": True}},
                       {"response": "{}", "structured_output": {}}):
            with self.subTest(fields=fields), patch.dict(self.output, fields):
                with self.assertRaises(ReviewError) as failure:
                    self.review()
                self.assertTrue(failure.exception.received)
                self.assertNotIn("PRIVATE", str(failure.exception))
        self.output["status"] = "ERROR"
        with self.assertRaises(ReviewError):
            self.review()

    def test_model_metadata(self):
        self.output["model"] = self.model
        self.assertEqual(self.review(), self.answer)
        self.assertEqual(self.client.reported_model, self.model)
        self.output["model"] = "other"
        with self.assertRaises(ReviewError):
            self.review()
        self.assertIsNone(self.client.reported_model)

    def test_changed_input_is_rejected(self):
        self.inspect = lambda args, opts: (opts["cwd"] / "packet.txt").write_bytes(b"changed")
        with self.assertRaises(ReviewError):
            self.review()
