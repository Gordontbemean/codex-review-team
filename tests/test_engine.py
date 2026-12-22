"""Exercise real state transitions in a temporary home with two synthetic clients."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from review_team import engine
from review_team.antigravity import ReviewError
from review_team.packet import freeze


class DemoClient:
    def __init__(self, calls, off, reject, failure, mutate):
        self.calls, self.off = calls, off
        self.reject, self.failure, self.mutate = reject, failure, mutate
        self.reported_model = None

    def availability(self, family, model):
        return family != self.off, "no quota"

    def review(self, family, model, prompt, schema, images):
        self.reported_model = model
        data = json.loads(prompt.splitlines()[-1])
        self.calls.append((family, data))
        if self.failure:
            raise self.failure
        if self.mutate:
            self.mutate()
        sample = dict(file="report.txt", status="PASS", quote="predicted output was 20.0 mV")
        if family == self.reject:
            sample["status"] = "BLOCKER"
        return dict(token=data["token"], images=[], decision="PASS",
                    coverage=[dict(file="report.txt", quote=sample["quote"],
                                   observation="The report explicitly states a prediction.")],
                    facts=[dict(id="output", unit="mV", value="20", work="10 multiplied by 2")],
                    requirements=[
                        dict(sample, id="R1", reason="The gain doubles the input."),
                        dict(sample, id="R2", reason="The source is explicitly predicted.")],
                    challenge=dict(sample, test="Convert to volts and back again",
                                   result="The voltage was still 0.020 V."))


class Engine(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.base = Path(td.name).resolve()
        patcher = patch.object(engine, "state_home", return_value=self.base / "state")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.folder = self.base / "job with spaces"
        shutil.copytree(ROOT / "examples/gain", self.folder)
        self.job = self.folder / "job.json"
        self.calls = []
        self.packet = freeze(self.job)
        self.version = self.packet.version

    def check(self):
        self.packet = freeze(self.job)
        self.version = self.packet.version
        return engine.prove(self.packet, "check.py")

    def review(self, *, off=None, reject=None, failure=None, mutate=None):
        return engine.review(self.packet, self.version, provider=lambda _:
                             DemoClient(self.calls, off, reject, failure, mutate))

    def test_simulated_draft_edit_split_reviews_and_local_delivery(self):
        """The clients are fixtures. Only the local checks and file operations are real."""
        from test_codex_client import Script
        from review_team import codex_client

        def fake_turn(prompt, result):
            fake = Script()
            fake.answer = lambda thread, route, text: result
            preview = codex_client.execute(prompt, factory=fake)
            response = codex_client.execute(prompt, mode="send", factory=fake,
                                            preview_id=preview["preview_id"])
            self.assertFalse(response["approval"])
            return response["text"]

        draft = fake_turn("Draft a report on the synthetic amplifier.",
                          (self.folder / "before.txt").read_text(encoding="utf-8"))
        output = self.folder / "report.txt"
        intended = output.read_text(encoding="utf-8")
        prompt = "Edit the following claims without changing their meaning.\n" + draft
        unsafe = fake_turn(prompt, intended.replace("predicted", "measured"))
        output.write_text(unsafe, encoding="utf-8")
        with self.assertRaises(ValueError):
            freeze(self.job)
        self.assertFalse(self.calls)
        output.write_text(fake_turn(prompt, intended), encoding="utf-8")
        self.assertEqual(self.check()["status"], "CHECK_OK")
        self.assertEqual(self.review(off="gemini")["status"], "DRAFT")
        self.assertEqual(self.review(off="claude")["status"], "REVIEW_PASS")
        self.assertEqual([family for family, _ in self.calls], ["claude", "gemini"])
        self.assertFalse(engine.deliver(self.packet, "checked", version=self.version)["uploaded"])
        self.assertEqual(engine.deliver(self.packet, "checked")["status"], "MATCH")
        self.assertEqual((self.folder / "checked" / output.name).read_bytes(), output.read_bytes())

    def test_unidentified_review_remains_a_draft(self):
        self.check()
        class Unidentified(DemoClient):
            def review(self, *args):
                report = super().review(*args)
                self.reported_model = None
                return report
        out = engine.review(self.packet, self.version, provider=lambda _:
                            Unidentified(self.calls, None, None, None, None))
        self.assertFalse(out["accepted"])
        self.assertEqual(out["status"], "DRAFT")
        self.assertTrue(all(x["decision"] == "UNVERIFIED" for x in out["reviewers"].values()))
        with self.assertRaises(ValueError):
            engine.deliver(self.packet, "out", version=self.version)

    def test_final_freeze_error_cannot_resurrect_pass(self):
        self.check()
        with patch.object(engine, "freeze", side_effect=[self.packet, self.packet,
                                                       ValueError("file not ready")]):
            with self.assertRaises(ValueError):
                self.review()
        self.assertEqual(engine.status(self.packet)["status"], "STALE")
        self.check()
        self.assertEqual(engine.status(self.packet)["accepted"], [])

    def test_review_never_publishes_early_pass(self):
        self.check()
        snapshots = []
        def capture(path, runs):
            snapshots.append(json.loads(json.dumps(runs)))
            real_save(path, runs)
        real_save = engine.save
        with patch.object(engine, "save", side_effect=capture):
            self.review()
        self.assertEqual(engine.assess(self.packet, snapshots[-1])["status"], "REVIEW_PASS")
        for old in snapshots[:-1]:
            self.assertFalse(engine.assess(self.packet, old)["accepted"])

    def test_interrupted_recheck_does_not_reuse_an_invalid_run(self):
        self.check()
        self.review()
        with patch.object(engine, "_checker", side_effect=ValueError("failed recheck")):
            with self.assertRaises(ValueError):
                self.check()
        self.check()
        self.assertFalse(engine.status(self.packet)["accepted"])

    def test_partial_rejection_blocks_retry(self):
        self.check()
        class NoChallenge(DemoClient):
            def review(self, *args):
                report = super().review(*args)
                report.pop("challenge")
                return report
        result = engine.review(self.packet, self.version, provider=lambda _:
                               NoChallenge(self.calls, "gemini", "claude", None, None))
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(self.review()["status"], "FAIL")
        self.assertEqual(len(self.calls), 1)

    def test_citations_must_cover_the_delivery_and_not_only_an_attachment(self):
        job = json.loads(self.job.read_bytes())
        path = self.folder / "written.txt"
        path.write_text("The main report was here.", encoding="utf-8")
        job["files"].append(path.name)
        job["artifacts"] = [{"source": path.name, "target": "personal-target.txt"}]
        self.job.write_text(json.dumps(job), encoding="utf-8")
        self.check()
        self.assertEqual(self.review()["status"], "DRAFT")
        for _, packet in self.calls:
            self.assertEqual(packet["delivery_copies"], [[path.name]])
            self.assertNotIn("personal-target.txt", json.dumps(packet))

    def test_requires_local_proof(self):
        self.assertEqual(engine.status(self.packet)["status"], "UNPROVEN")
        with self.assertRaises(ValueError):
            self.review()
        self.assertEqual(self.calls, [])

    def test_preflight_no_state(self):
        self.assertFalse(self.packet.preview()["approval"])
        self.assertFalse(engine.record_path(self.packet).exists())

    def test_job_and_script_changes(self):
        self.check()
        self.review()
        path = self.folder / "check.py"
        path.write_text("print('OK')")
        self.assertEqual(engine.status(self.packet)["status"], "STALE")
        with self.assertRaises(ValueError):
            self.check()
        self.assertEqual(engine.status(self.packet)["status"], "STALE")

    def test_failed_checker(self):
        (self.folder / "check.py").write_text("raise SystemExit(1)")
        with self.assertRaises(ValueError):
            self.check()

    def test_split_and_blind(self):
        self.check()
        a = self.review(off="gemini")
        self.assertEqual(a["accepted"], ["claude"])
        self.assertEqual(a["status"], "DRAFT")
        with self.assertRaises(ValueError):
            engine.deliver(self.packet, "out", version=self.version)
        self.assertEqual(self.review(off="claude")["status"], "REVIEW_PASS")
        self.assertEqual(self.review()["status"], "REVIEW_PASS")
        self.assertEqual([x[0] for x in self.calls], ["claude", "gemini"])
        a, b = [x[1] for x in self.calls]
        self.assertNotEqual(a.pop("token"), b.pop("token"))
        self.assertEqual(a, b)
        self.assertNotIn("before.txt", json.dumps(a))
        self.assertNotIn("quality.json", json.dumps(a))
        self.assertNotIn("tol", a["recompute"][0])
        self.assertEqual(a["your_previous_blocker"], "")

    def test_no_spend_on_existing_fail(self):
        self.check()
        self.assertEqual(self.review(off="claude", reject="gemini")["status"], "FAIL")
        self.assertEqual(self.review()["status"], "FAIL")
        self.assertEqual(len(self.calls), 1)

    def test_hold_during_cooldown(self):
        self.check()
        a = self.review(off="gemini", failure=ReviewError("timeout", retry_after=180))
        self.assertGreater(a["reviewers"]["claude"]["retry_at"], 0)
        self.assertEqual(self.review(off="gemini")["skipped"]["claude"], "cooldown")
        self.assertEqual(len(self.calls), 1)

    def test_bad_reply_counts_and_bounded_retry(self):
        self.check()
        with patch.object(engine.time, "time", return_value=1000):
            self.review(off="gemini", failure=ReviewError("malformed", received=True))
        with patch.object(engine.time, "time", return_value=2000):
            self.review(off="gemini", failure=ReviewError("malformed", received=True))
        result = self.review()
        self.assertEqual(result["status"], "DRAFT")
        self.assertEqual(result["skipped"], {"claude": "retry limit reached"})
        self.assertEqual(result["accepted"], ["gemini"])
        self.assertEqual(self.review()["attempted"], [])
        self.assertEqual([c[0] for c in self.calls], ["claude", "claude", "gemini"])

    def test_frozen_version(self):
        self.check()
        self.review()
        data = self.job.read_bytes()
        job = json.loads(data)
        job["purpose"] = "Review the revised claim"
        self.job.write_text(json.dumps(job))
        self.assertEqual(engine.status(freeze(self.job))["status"], "STALE")
        self.check()
        self.assertFalse(engine.status(self.packet)["accepted"])
        self.job.write_bytes(data)
        self.assertEqual(engine.status(freeze(self.job))["status"], "STALE")

    def test_changed_during_review(self):
        self.check()
        f = self.folder / "measurements.json"
        original = f.read_bytes()
        with self.assertRaises(ValueError):
            self.review(off="gemini", mutate=lambda: f.write_bytes(original + b"\n"))
        f.write_bytes(original)
        self.assertEqual(engine.status(self.packet)["status"], "STALE")

    def test_no_unrequested_contact(self):
        self.check()
        with self.assertRaises(ValueError):
            engine.review(self.packet, "wrong", provider=lambda _: self.fail("Unexpected provider"))
        with self.assertRaises(ValueError):
            engine.review(self.packet, self.version, models={"gemini": "claude-1", "claude": "claude-1"},
                          provider=lambda _: self.fail("Maker conflict"))

    def test_release_no_overwrite(self):
        self.check()
        self.review()
        out = self.folder / "out"
        with self.assertRaises(ValueError):
            engine.deliver(self.packet, "out", version="stale")
        self.assertFalse(out.exists())
        self.assertFalse(engine.deliver(self.packet, "out", version=self.version)["uploaded"])
        self.assertEqual(engine.deliver(self.packet, "out")["status"], "MATCH")
        with self.assertRaises(ValueError):
            engine.deliver(self.packet, "out", version=self.version)
        with self.assertRaises(ValueError):
            engine.deliver(self.packet, "../other", version=self.version)
        (out / "extra.txt").write_text("student notes")
        with self.assertRaises(ValueError):
            engine.deliver(self.packet, "out")
        (out / "extra.txt").unlink()
        (out / "report.txt").write_text("modified")
        with self.assertRaises(ValueError):
            engine.deliver(self.packet, "out")

    def test_history_checksum(self):
        self.check()
        self.review()
        history = engine.record_path(self.packet)
        history.write_text(history.read_text(encoding="utf-8").replace("PASS", "FAIL"), encoding="utf-8")
        with self.assertRaises(ValueError):
            engine.status(self.packet)

    def test_new_proof_requires_fresh_reviews(self):
        script = self.folder / "check.py"
        for i in range(3):
            script.write_bytes(script.read_bytes() + b"\n# revised checker\n")
            self.check()
            self.assertFalse(engine.status(self.packet)["accepted"])
            self.assertEqual(self.review()["status"], "REVIEW_PASS")
        self.assertEqual(len(self.calls), 6)

    def test_changing_checker_does_not_override_rejection(self):
        self.check()
        self.review(reject="claude")
        checker = self.folder / "check.py"
        checker.write_bytes(checker.read_bytes() + b"\n# changed\n")
        self.check()
        self.assertEqual(self.review()["status"], "FAIL")
        report = engine.status(self.packet, show=True)
        self.assertTrue(report["reviewers"]["claude"]["model"])
        self.assertEqual(report["blocking_receipts"][0]["event"]["family"], "claude")
        self.assertIn("source", report["blocking_receipts"][0]["proof"])
        self.assertEqual(len(self.calls), 2)

    def test_bound_archive(self):
        import zipfile
        job = json.loads(self.job.read_bytes())
        with zipfile.ZipFile(self.folder / "results.zip", "w") as archive:
            archive.write(self.folder / "report.txt", "result.txt")
        job["artifacts"].append(dict(source="results.zip", target="results.zip",
                                     members=["result.txt"], copies=["report.txt"]))
        self.job.write_text(json.dumps(job))
        with self.assertRaisesRegex(ValueError, "bindings"):
            self.check()
        with (self.folder / "check.py").open("a", encoding="utf-8") as f:
            f.write('''
import zipfile, hashlib
content = Path("report.txt").read_bytes()
with zipfile.ZipFile("results.zip") as archive:
    if archive.read("result.txt") != content:
        raise SystemExit(1)
print("BIND " + json.dumps({
    "target": "results.zip",
    "sha256": hashlib.sha256(Path("results.zip").read_bytes()).hexdigest(),
    "copies": {"report.txt": hashlib.sha256(content).hexdigest()}
}))
''')
        self.check()
        self.assertEqual(self.review()["status"], "REVIEW_PASS")
        self.assertEqual(engine.deliver(self.packet, "release", version=self.version)["status"], "MATCH")
        self.assertEqual((self.folder / "release/results.zip").read_bytes(),
                         (self.folder / "results.zip").read_bytes())

    def test_plain_text_delivery_must_be_reviewed(self):
        job = json.loads(self.job.read_bytes())
        (self.folder / "extra.txt").write_text("Unreviewed file.")
        job["artifacts"][0]["source"] = "extra.txt"
        self.job.write_text(json.dumps(job))
        with self.assertRaises(ValueError):
            self.check()

    def test_local_confidentiality(self):
        self.check()
        self.review()
        self.assertTrue(engine.status(self.packet, show=True)["receipts"])
        self.assertNotIn("receipts", engine.status(self.packet))
        self.assertFalse(any(p.name == "history.json" for p in self.folder.rglob("*")))

    def test_isolated_cli(self):
        def cli(*args):
            return subprocess.run([sys.executable, "-B", "-I", "-S", str(ROOT / "review_team/__main__.py"),
                                   *args], cwd=self.base, capture_output=True, timeout=20,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(json.loads(cli("demo").stdout)["status"], "DEMO_OK")
        self.assertEqual(cli("init", "synthetic").returncode, 0)
        self.assertNotEqual(cli("init", "synthetic").returncode, 0)
        self.assertEqual(json.loads(cli("preflight", "synthetic/job.json").stdout)["version"], self.version)
        # Missing --live is rejected in argparse before any provider is constructed.
        self.assertEqual(cli("review", "synthetic/job.json", "--confirm", self.version).returncode, 2)
        self.assertNotEqual(cli("release", "synthetic/job.json", "--confirm", self.version).returncode, 0)
        self.assertFalse((self.base / "synthetic/submission").exists())


if __name__ == "__main__":
    unittest.main()
