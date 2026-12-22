"""Offline examples for the evidence ledger, the checker and the review contract."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from review_team import quality as q


class EvidenceChecks(unittest.TestCase):
    def setUp(self):
        self.job = dict(kind="major", checks="pass", quality="quality.json", brief="brief.txt",
                        files=["work.txt", "plot.png"], artifacts=["result.txt"], purpose="Check the mean")
        self.ids = ["R1", "R2"]
        self.quote = "The mean was 2.50 V."
        self.sections = {
            "brief.txt": "R1 Calculate the mean.\nR2 Plot the samples.",
            "work.txt": "Samples were 2 V and 3 V.\n" + self.quote,
            "plot.png": "Open the staged picture image1.png",
        }
        location = dict(file="work.txt", quote=self.quote)
        self.fact = dict(id="mean", r="R1", value="2.50", unit="V", tol="0.005", **location)
        self.ledger = dict(
            countercheck=dict(risk="Local sentinel", test="Swap the samples",
                              observed="The average remains unchanged", **location),
            facts=[self.fact], edits=[dict(file="work.txt", before_file="local/before.txt")],
        )
        self.original = b"Samples were 2 V and 3 V.\nThe average was 2.50 V."
        self.answer = dict(
            token="run1", coverage=[],
            requirements=[
                dict(id="R1", status="PASS", reason="The sample mean uses both voltages", **location),
                dict(id="R2", status="MINOR", reason="The plot includes a point for each sample",
                     file="work.txt", quote="Samples were 2 V and 3 V."),
            ],
            challenge=dict(status="PASS", test="Reverse sample order",
                           result="The sum and divisor are unchanged", **location),
            facts=[dict(id="mean", value="2.5", unit="V", work="Five volts divided by two")],
            images=[dict(name="image1.png", observation="Two plotted points rise from 2 to 3 V")],
            decision="PASS",
        )

    def prepare(self):
        self.local = {"quality.json": json.dumps(self.ledger).encode("utf-8-sig"),
                      "local/before.txt": self.original}
        return q.prepare(self.job, self.sections, self.ids, self.local.__getitem__)

    def outcome(self, answer=None):
        evidence, _ = self.prepare()
        return q.evaluate(json.dumps(self.answer if answer is None else answer), "run1", evidence)[0]

    def test_private_ledger_and_prompt(self):
        evidence, hashes = self.prepare()
        self.assertEqual(hashes, {k: hashlib.sha256(v).hexdigest() for k, v in self.local.items()})
        self.assertEqual(json.loads(json.dumps(evidence)), self.sections)
        prompt = q.prompt(self.job, evidence, "run1", "Check the chart")
        task = json.loads(prompt.splitlines()[-1])
        self.assertEqual(task["images"], ["image1.png"])
        self.assertEqual(task["recompute"][0]["context"], "The mean was [?] V.")
        self.assertEqual(task["your_previous_blocker"], "Check the chart")
        self.assertNotIn("before.txt", prompt)
        self.assertNotIn("Local sentinel", prompt)
        self.assertNotIn("0.005", prompt)
        self.assertEqual(self.outcome(), "PASS")

    def test_schema_is_closed(self):
        def visit(field):
            if field["type"] == "object":
                self.assertFalse(field["additionalProperties"])
                self.assertEqual(set(field["required"]), set(field["properties"]))
                for child in field["properties"].values():
                    visit(child)
            elif field["type"] == "array":
                visit(field["items"])
        schema = q.schema()
        visit(schema)
        self.assertEqual(set(schema["required"]), set(self.answer))

    def test_strict_json(self):
        for raw in ['{"x":{"k":1,"k":2}}', "NaN", "-Infinity", "1e999", "[" * 5000]:
            with self.subTest(raw=raw[:20]), self.assertRaises(ValueError):
                q.strict_loads(raw)
        self.assertEqual(q.strict_loads('[1, 0.5, "3"]'), [1, 0.5, "3"])

    def test_invalid_local_countercheck(self):
        for key, value in [("file", "brief.txt"), ("quote", "The mean was 2.4"),
                           ("risk", "OK"), ("observed", "looks good"), ("test", "")]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                saved = self.ledger["countercheck"]
                self.ledger["countercheck"] = {**saved, key: value}
                try:
                    self.prepare()
                finally:
                    self.ledger["countercheck"] = saved

    def test_ledger_must_be_private(self):
        self.sections["QUALITY.json"] = "Accidentally shared"
        with self.assertRaisesRegex(ValueError, "reviewer inputs"):
            self.prepare()

    def test_unsafe_or_shared_originals(self):
        for path in ("Work.TXT", "local/../work.txt", "./work.txt", "local//original",
                     "/work.txt", "work.txt.", "a:b", r"local\before.txt", "NUL", None):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.ledger["edits"][0]["before_file"] = path
                self.prepare()

    def test_edit_alignment_and_marker_changes(self):
        for content in [b"Samples were 2 V and 3 V.", self.original.replace(b"2.50 V", b"2.50 mV")]:
            with self.subTest(content=content), self.assertRaises(ValueError):
                self.original = content
                self.prepare()

    def test_fact_count_and_identity(self):
        for rows in [[], [self.fact] * 2, [{**self.fact, "r": "R3"}],
                     [{**self.fact, "id": "?"}], [{**self.fact, "id": f"f{i}"} for i in range(49)]]:
            with self.subTest(count=len(rows)), self.assertRaises(ValueError):
                self.ledger["facts"] = rows
                self.prepare()

    def test_quantity_truncation(self):
        self.ledger.update(edits=[], no_edit="No edits requested")
        for actual, quote, value, unit in [
            ("The mean was 2.50 V.", "was 2.50", "2.50", ""),
            ("The mean was 2.50 V/s.", "was 2.50 V", "2.50", "V"),
            ("The mean was 2.50 V².", "was 2.50 V", "2.50", "V"),
            ("The mean was 2.50 V.", "was 2.5", "2.5", ""),
            ("The mean was 2.50%.", "was 2.50", "2.50", ""),
            ("The mean was 2.50 μV.", "was 2.50", "2.50", ""),
            ("The mean was 2.50 V.", "was 2.50 V", "2", ".50 V"),
            ("The mean was 2.50 V.", "was 2.50 V", "2.5", "0 V"),
            ("The mean was 2e-3 V.", "was 2e-3 V", "2", "e-3 V"),
            ("The mean was 12.50 V.", "2.50 V.", "2.50", "V"),
            ("The mean was −2.50 V.", "2.50 V.", "2.50", "V"),
            ("The mean was - 2.50 V.", "2.50 V.", "2.50", "V"),
            ("The mean was 1 020.0 mV.", "was 1 020.0 mV", "020.0", "mV"),
            ("The mean was 2.50 kWh.", "was 2.50", "2.50", ""),
            ("The mean was 2.50 dBm.", "was 2.50", "2.50", ""),
            ("The mean was 2.50 mm Hg.", "was 2.50 mm", "2.50", "mm"),
            ("The mean was 2.50 × 10^4 V.", "was 2.50", "2.50", ""),
            (self.quote * 2, self.quote, "2.50", "V"),
        ]:
            with self.subTest(actual=actual), self.assertRaisesRegex(ValueError, "signed value"):
                self.sections["work.txt"] = actual
                self.ledger["countercheck"]["quote"] = "The mean"
                self.fact.update(quote=quote, value=value, unit=unit)
                self.prepare()

    def test_unicode_sign_and_scientific_notation(self):
        self.ledger.update(edits=[], no_edit="Original calculation")
        text = "The mean was −2.50e-3 V."
        self.sections["work.txt"] = text
        self.ledger["countercheck"]["quote"] = text
        self.fact.update(quote=text, value="-2.50e-3", tol="0.000005")
        evidence, _ = self.prepare()
        self.assertIn("The mean was [?] V.", q.prompt(self.job, evidence, "run1", None))
        q.check_output(evidence, b'FACT {"id":"mean","value":"-0.002505","unit":"V"}')

    def test_tolerance(self):
        for tol in ["0.00500000000000000000001", "-0.001", "NaN", 0, "1e9999"]:
            with self.subTest(tol=tol), self.assertRaises(ValueError):
                self.fact["tol"] = tol
                self.prepare()

    def test_output_exactly_one_per_fact(self):
        evidence, _ = self.prepare()
        line = b'FACT {"id":"mean","value":"2.505","unit":"V"}'
        q.check_output(evidence, b"Running check\r\n" + line)
        for data in [b"", line + b"\n" + line, line.replace(b"mean", b"other"),
                     line.replace(b"2.505", b"2.505000000000000000000000000000001"),
                     line.replace(b'"V"', b'"mV"'), line.replace(b'"V"', b'"V","unit":"V"')]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                q.check_output(evidence, data)

    def test_without_numbers_images_or_edits(self):
        del self.sections["plot.png"]
        self.job["files"].remove("plot.png")
        self.ledger.update(facts=[], no_numbers="No pivotal claims",
                           edits=[], no_edit="No language edits")
        self.answer.update(facts=[], images=[])
        self.assertEqual(self.outcome(), "PASS")
        evidence, _ = self.prepare()
        q.check_output(evidence, b"All checks passed")
        with self.assertRaises(ValueError):
            q.check_output(evidence, b'FACT {"id":"extra","value":"1","unit":""}')

    def test_partial_blocker_and_partial_conflict(self):
        for partial in ({"decision": "FAIL"}, {"requirements": [{"status": "BLOCKER"}]},
                        {"decision": "INCOMPLETE",
                         "facts": [dict(id="mean", value="250", unit="V")]}):
            self.assertEqual(self.outcome(dict(partial, token="run1")), "FAIL")
            self.assertEqual(self.outcome(dict(partial, token="different")), "INCOMPLETE")

    def test_blockers_and_disagreements(self):
        for key, value in [("decision", "FAIL"), ("challenge", {"status": "BLOCKER"}),
                           ("requirements", [{"status": "BLOCKER"}])]:
            self.assertEqual(self.outcome({**self.answer, key: value}), "FAIL")
        for issue in [dict(value="2.506"), dict(unit="mV")]:
            answer = deepcopy(self.answer)
            answer["facts"][0].update(issue)
            self.assertEqual(self.outcome(answer), "FAIL")

    def test_reports_require_full_distinct_evidence(self):
        for key in ("images", "facts", "requirements"):
            for replacement in ([], self.answer[key] * 2, [None]):
                with self.subTest(key=key):
                    self.assertEqual(self.outcome({**self.answer, key: replacement}), "INCOMPLETE")
        for field, changes in [
            ("requirements", dict(reason=self.answer["requirements"][1]["reason"])),
            ("requirements", dict(file="brief.txt", quote="Plot the samples.")),
            ("requirements", dict(quote="The mean was 2.500 V.")),
            ("requirements", dict(status="UNCHECKED")),
            ("requirements", dict(id="R2")),
            ("challenge", dict(test="OK")),
            ("challenge", dict(file="plot.png")),
            ("challenge", dict(result="Looks good to me")),
            ("images", dict(name="plot.png")),
            ("images", dict(observation="OK")),
            ("facts", dict(value="NaN")),
            ("facts", dict(work="Correct", unknown="extra")),
        ]:
            with self.subTest(field=field, changes=changes):
                report = deepcopy(self.answer)
                target = report[field] if field == "challenge" else report[field][0]
                target.update(changes)
                self.assertEqual(self.outcome(report), "INCOMPLETE")

    def test_invalid_or_stale_reply(self):
        evidence, _ = self.prepare()
        valid = json.dumps(self.answer)
        for raw in [valid, "{}", "null", "[", "NaN", valid.replace("{", '{"token":"run2",', 1)]:
            self.assertEqual(q.evaluate(raw, "run2", evidence)[0], "INCOMPLETE")


if __name__ == "__main__":
    unittest.main()
